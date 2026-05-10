"""
WebSocket Server – FastAPI-based multiplayer server for MTG Tabletop.

Manages lobby connections, rooms (with settings, ready system, host migration),
player connections, and broadcasts.

Run standalone:
    python run_server.py
Or:
    uvicorn server.ws_server:app --host 0.0.0.0 --port 8765
"""

from __future__ import annotations

import json
import logging
import uuid as uuid_mod
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from game.protocol import (
    MessageType,
    msg_error,
    msg_game_started,
    msg_host_changed,
    msg_lobby_chat,
    msg_lobby_users,
    msg_player_joined,
    msg_player_left,
    msg_room_list,
    msg_room_update,
)

logger = logging.getLogger(__name__)

app = FastAPI(title="MTG Tabletop Server", version="0.3.0")


# ======================================================================
# Data structures
# ======================================================================


@dataclass
class LobbyConnection:
    """A user connected to the lobby (may or may not be in a room)."""
    ws_id: int
    username: str
    websocket: WebSocket
    status: str = "idle"        # idle | in_lobby | playing
    current_room: str = ""      # room_id if in a room


@dataclass
class RoomPlayer:
    """A player inside a room."""
    ws_id: int
    username: str
    websocket: WebSocket
    deck_name: str = ""
    deck_card_count: int = 0
    ready: bool = False


@dataclass
class Room:
    """A game room with settings, players, and ready system."""
    room_id: str
    room_name: str
    host_ws_id: int
    host_name: str
    format: str = "Commander"
    starting_life: int = 40
    max_players: int = 4
    password: str = ""          # empty = no password
    private: bool = False
    spectators: bool = True
    turn_timer: int = 0         # seconds, 0 = none
    started: bool = False
    players: dict[int, RoomPlayer] = field(default_factory=dict)  # ws_id → player

    @property
    def player_count(self) -> int:
        return len(self.players)

    @property
    def all_ready(self) -> bool:
        if self.player_count < 2:
            return False
        return all(p.ready for p in self.players.values())

    def to_summary(self) -> dict[str, Any]:
        """Public room info for the game list (excludes password value)."""
        return {
            "room_id": self.room_id,
            "room_name": self.room_name,
            "host": self.host_name,
            "player_count": self.player_count,
            "max_players": self.max_players,
            "format": self.format,
            "status": "Playing" if self.started else "Waiting",
            "locked": bool(self.password),
            "private": self.private,
            "players": [p.username for p in self.players.values()],
        }

    def to_room_state(self) -> dict[str, Any]:
        """Full room state sent to room members (includes settings + ready)."""
        return {
            "room_id": self.room_id,
            "room_name": self.room_name,
            "host": self.host_name,
            "host_ws_id": self.host_ws_id,
            "format": self.format,
            "starting_life": self.starting_life,
            "max_players": self.max_players,
            "locked": bool(self.password),
            "private": self.private,
            "spectators": self.spectators,
            "turn_timer": self.turn_timer,
            "started": self.started,
            "all_ready": self.all_ready,
            "players": [
                {
                    "username": p.username,
                    "deck_name": p.deck_name,
                    "deck_card_count": p.deck_card_count,
                    "ready": p.ready,
                    "is_host": p.ws_id == self.host_ws_id,
                }
                for p in self.players.values()
            ],
        }


# Global state
_lobby: dict[int, LobbyConnection] = {}  # ws_id → connection
_rooms: dict[str, Room] = {}


# ======================================================================
# Helpers
# ======================================================================


def _get_lobby_users() -> list[dict[str, Any]]:
    """Build user list with statuses."""
    return [
        {"username": c.username, "status": c.status}
        for c in _lobby.values()
    ]


async def _broadcast_lobby(
    message: dict[str, Any], exclude_ws_id: int | None = None
) -> None:
    broken: list[int] = []
    for ws_id, conn in _lobby.items():
        if ws_id == exclude_ws_id:
            continue
        try:
            await conn.websocket.send_json(message)
        except Exception:
            broken.append(ws_id)
    for ws_id in broken:
        _lobby.pop(ws_id, None)


async def _broadcast_room(
    room: Room, message: dict[str, Any], exclude_ws_id: int | None = None
) -> None:
    broken: list[int] = []
    for ws_id, player in room.players.items():
        if ws_id == exclude_ws_id:
            continue
        try:
            await player.websocket.send_json(message)
        except Exception:
            broken.append(ws_id)
    for ws_id in broken:
        room.players.pop(ws_id, None)


async def _send_user_list() -> None:
    await _broadcast_lobby(msg_lobby_users(_get_lobby_users()))


async def _send_room_list_to(ws: WebSocket) -> None:
    # Only send non-private rooms
    rooms = [r.to_summary() for r in _rooms.values() if not r.private]
    await ws.send_json(msg_room_list(rooms))


async def _broadcast_room_list() -> None:
    rooms = [r.to_summary() for r in _rooms.values() if not r.private]
    await _broadcast_lobby(msg_room_list(rooms))


async def _broadcast_room_state(room: Room) -> None:
    """Send full room state to all members."""
    await _broadcast_room(room, msg_room_update(room.to_room_state()))


async def _handle_host_migration(room: Room) -> None:
    """Pick the oldest remaining player as new host."""
    if room.players:
        new_host_ws_id = next(iter(room.players))
        new_host = room.players[new_host_ws_id]
        room.host_ws_id = new_host_ws_id
        room.host_name = new_host.username
        await _broadcast_room(
            room,
            msg_host_changed(room.room_id, new_host.username),
        )
        await _broadcast_room_state(room)
        logger.info(
            "Host migrated to '%s' in room %s",
            new_host.username, room.room_id,
        )


async def _remove_player_from_room(
    ws_id: int, room: Room
) -> None:
    """Remove a player from a room and handle cleanup."""
    player = room.players.pop(ws_id, None)
    if not player:
        return

    # Update lobby status
    lobby_conn = _lobby.get(ws_id)
    if lobby_conn:
        lobby_conn.status = "idle"
        lobby_conn.current_room = ""

    # Notify room
    await _broadcast_room(
        room,
        msg_player_left(room.room_id, player.username),
    )

    if room.player_count == 0:
        _rooms.pop(room.room_id, None)
        logger.info("Room %s removed (empty).", room.room_id)
    elif ws_id == room.host_ws_id:
        # Host left — migrate
        await _handle_host_migration(room)

    await _broadcast_room_list()
    await _send_user_list()


# ======================================================================
# WebSocket endpoint
# ======================================================================


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    ws_id = id(websocket)
    username: str | None = None

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json(msg_error("Invalid JSON", "PARSE_ERROR"))
                continue

            msg_type = message.get("type")

            # ── LOBBY CONNECT ────────────────────────────────
            if msg_type == str(MessageType.LOBBY_CONNECT):
                username = message.get("username", "Anon")
                _lobby[ws_id] = LobbyConnection(
                    ws_id=ws_id, username=username, websocket=websocket,
                )
                logger.info("User '%s' connected to lobby", username)

                await websocket.send_json(msg_lobby_users(_get_lobby_users()))
                await _send_room_list_to(websocket)

                sys_msg = msg_lobby_chat("Server", f"{username} joined the lobby.")
                await _broadcast_lobby(sys_msg, exclude_ws_id=ws_id)
                await _send_user_list()

            # ── LOBBY CHAT ───────────────────────────────────
            elif msg_type == str(MessageType.LOBBY_CHAT):
                text = message.get("text", "")
                sender = message.get("username", username or "Anon")
                if text:
                    await _broadcast_lobby(msg_lobby_chat(sender, text))

            # ── CREATE ROOM ──────────────────────────────────
            elif msg_type == str(MessageType.CREATE_ROOM):
                room_name = message.get("room_name", "Untitled Game")
                room_id = str(uuid_mod.uuid4())[:8]
                room = Room(
                    room_id=room_id,
                    room_name=room_name,
                    host_ws_id=ws_id,
                    host_name=username or "Host",
                    format=message.get("format", "Commander"),
                    starting_life=message.get("starting_life", 40),
                    max_players=message.get("max_players", 4),
                    password=message.get("password", ""),
                    private=message.get("private", False),
                    spectators=message.get("spectators", True),
                    turn_timer=message.get("turn_timer", 0),
                )
                # Auto-join host into the room
                room.players[ws_id] = RoomPlayer(
                    ws_id=ws_id,
                    username=username or "Host",
                    websocket=websocket,
                )
                _rooms[room_id] = room

                # Update lobby status
                lobby_conn = _lobby.get(ws_id)
                if lobby_conn:
                    lobby_conn.status = "in_lobby"
                    lobby_conn.current_room = room_id

                await websocket.send_json({
                    "type": "room_created",
                    "room_id": room_id,
                    "room_name": room_name,
                })
                await websocket.send_json(
                    msg_room_update(room.to_room_state())
                )
                await _broadcast_room_list()
                await _send_user_list()
                logger.info(
                    "Room '%s' (%s) created by %s",
                    room_name, room_id, username,
                )

            # ── LIST ROOMS ───────────────────────────────────
            elif msg_type == str(MessageType.LIST_ROOMS):
                await _send_room_list_to(websocket)

            # ── JOIN ROOM ────────────────────────────────────
            elif msg_type == str(MessageType.JOIN):
                room_id = message.get("room")
                room = _rooms.get(room_id)
                if room is None:
                    await websocket.send_json(
                        msg_error("Room not found", "ROOM_NOT_FOUND")
                    )
                    continue

                # Password check
                if room.password:
                    pwd = message.get("password", "")
                    if pwd != room.password:
                        await websocket.send_json(
                            msg_error("Wrong password", "WRONG_PASSWORD")
                        )
                        continue

                # Max players check
                if room.player_count >= room.max_players:
                    await websocket.send_json(
                        msg_error("Room is full", "ROOM_FULL")
                    )
                    continue

                # Already started check
                if room.started:
                    await websocket.send_json(
                        msg_error("Game already in progress", "GAME_IN_PROGRESS")
                    )
                    continue

                pname = message.get("player_name", username or "Player")
                room.players[ws_id] = RoomPlayer(
                    ws_id=ws_id,
                    username=pname,
                    websocket=websocket,
                    deck_name=message.get("deck_name", ""),
                    deck_card_count=message.get("deck_card_count", 0),
                )

                # Update lobby status
                lobby_conn = _lobby.get(ws_id)
                if lobby_conn:
                    lobby_conn.status = "in_lobby"
                    lobby_conn.current_room = room_id

                # Notify room
                await _broadcast_room(
                    room,
                    msg_player_joined(room_id, pname),
                    exclude_ws_id=ws_id,
                )
                # Send full room state to joiner
                await websocket.send_json(
                    msg_room_update(room.to_room_state())
                )
                await _broadcast_room_state(room)
                await _broadcast_room_list()
                await _send_user_list()
                logger.info("Player '%s' joined room %s", pname, room_id)

            # ── PLAYER READY ─────────────────────────────────
            elif msg_type == str(MessageType.PLAYER_READY):
                room_id = message.get("room")
                room = _rooms.get(room_id)
                if room and ws_id in room.players:
                    room.players[ws_id].ready = message.get("ready", False)
                    await _broadcast_room_state(room)
                    logger.info(
                        "Player '%s' ready=%s in room %s",
                        room.players[ws_id].username,
                        room.players[ws_id].ready,
                        room_id,
                    )

            # ── UPDATE SETTINGS (host only) ──────────────────
            elif msg_type == str(MessageType.UPDATE_SETTINGS):
                room_id = message.get("room")
                room = _rooms.get(room_id)
                if room is None:
                    continue
                if ws_id != room.host_ws_id:
                    await websocket.send_json(
                        msg_error("Only the host can change settings", "NOT_HOST")
                    )
                    continue

                settings = message.get("settings", {})
                for key in (
                    "format", "starting_life", "max_players",
                    "password", "private", "spectators", "turn_timer",
                    "room_name",
                ):
                    if key in settings:
                        setattr(room, key, settings[key])

                # Auto-adjust life for Commander
                if "format" in settings and settings["format"] == "Commander":
                    if room.starting_life == 20:
                        room.starting_life = 40

                await _broadcast_room_state(room)
                await _broadcast_room_list()
                logger.info("Room %s settings updated by host", room_id)

            # ── START GAME (host only) ───────────────────────
            elif msg_type == str(MessageType.START_GAME):
                room_id = message.get("room")
                room = _rooms.get(room_id)
                if room is None:
                    continue
                if ws_id != room.host_ws_id:
                    await websocket.send_json(
                        msg_error("Only the host can start", "NOT_HOST")
                    )
                    continue
                if not room.all_ready:
                    await websocket.send_json(
                        msg_error("Not all players are ready", "NOT_ALL_READY")
                    )
                    continue

                room.started = True
                # Update all lobby statuses
                for p_ws_id in room.players:
                    lc = _lobby.get(p_ws_id)
                    if lc:
                        lc.status = "playing"

                await _broadcast_room(room, msg_game_started(room_id))
                await _broadcast_room_list()
                await _send_user_list()
                logger.info("Game started in room %s", room_id)

            # ── LEAVE ROOM ───────────────────────────────────
            elif msg_type == str(MessageType.LEAVE):
                room_id = message.get("room")
                room = _rooms.get(room_id)
                if room:
                    await _remove_player_from_room(ws_id, room)

            # ── CHAT (room-level) ────────────────────────────
            elif msg_type == str(MessageType.CHAT):
                room_id = message.get("room")
                room = _rooms.get(room_id)
                if room:
                    await _broadcast_room(room, message)

            else:
                await websocket.send_json(
                    msg_error(f"Unknown: {msg_type}", "UNKNOWN_TYPE")
                )

    except WebSocketDisconnect:
        logger.info("WebSocket disconnected: %s", username)
    except Exception:
        logger.exception("Unexpected error in WebSocket handler")
    finally:
        # Clean up room membership
        for room in list(_rooms.values()):
            if ws_id in room.players:
                await _remove_player_from_room(ws_id, room)

        # Clean up lobby
        if ws_id in _lobby:
            leaving_name = _lobby[ws_id].username
            _lobby.pop(ws_id, None)
            sys_msg = msg_lobby_chat("Server", f"{leaving_name} left the lobby.")
            await _broadcast_lobby(sys_msg)
            await _send_user_list()


# ======================================================================
# REST endpoints
# ======================================================================


@app.get("/rooms")
async def list_rooms() -> list[dict[str, Any]]:
    return [r.to_summary() for r in _rooms.values() if not r.private]


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "mtg-tabletop-server"}
