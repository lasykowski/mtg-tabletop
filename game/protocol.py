"""
Protocol – JSON message type definitions for the WebSocket communication
between MTG Tabletop clients and the server.
"""

from __future__ import annotations

from enum import Enum
from typing import Any


class MessageType(str, Enum):
    """Top-level message types in the WebSocket protocol."""

    # Client → Server
    JOIN = "join"              # Player joins a room
    LEAVE = "leave"            # Player leaves a room
    ACTION = "action"          # Game action (move card, tap, etc.)
    CHAT = "chat"              # Chat message (room-scoped)
    CREATE_ROOM = "create_room"
    LIST_ROOMS = "list_rooms"
    PLAYER_READY = "player_ready"        # Toggle ready status
    UPDATE_SETTINGS = "update_settings"  # Host changes room settings
    START_GAME = "start_game"            # Host starts the game

    # Server → Client
    SNAPSHOT = "snapshot"      # Full game state (sent on join)
    PLAYER_JOINED = "player_joined"
    PLAYER_LEFT = "player_left"
    ROOM_LIST = "room_list"
    ROOM_UPDATE = "room_update"    # Full room state broadcast
    GAME_STARTED = "game_started"  # Game has begun
    HOST_CHANGED = "host_changed"  # New host assigned
    ERROR = "error"

    # Lobby-level (no room required)
    LOBBY_CONNECT = "lobby_connect"
    LOBBY_DISCONNECT = "lobby_disconnect"
    LOBBY_CHAT = "lobby_chat"
    LOBBY_USERS = "lobby_users"

    def __str__(self) -> str:
        return self.value


def make_message(msg_type: MessageType, **kwargs: Any) -> dict[str, Any]:
    """Build a protocol message dict."""
    return {"type": str(msg_type), **kwargs}


# ======================================================================
# Client → Server message builders
# ======================================================================


def msg_join(
    room_id: str, player_name: str, password: str = "",
    deck_name: str = "", deck_card_count: int = 0,
) -> dict[str, Any]:
    """Build a JOIN message."""
    return make_message(
        MessageType.JOIN,
        room=room_id,
        player_name=player_name,
        password=password,
        deck_name=deck_name,
        deck_card_count=deck_card_count,
    )


def msg_leave(room_id: str) -> dict[str, Any]:
    """Build a LEAVE message."""
    return make_message(MessageType.LEAVE, room=room_id)


def msg_action(room_id: str, action: dict[str, Any]) -> dict[str, Any]:
    """Build an ACTION message wrapping a GameAction dict."""
    return make_message(MessageType.ACTION, room=room_id, action=action)


def msg_chat(room_id: str, text: str) -> dict[str, Any]:
    """Build a CHAT message (room-scoped)."""
    return make_message(MessageType.CHAT, room=room_id, text=text)


def msg_create_room(
    room_name: str,
    format: str = "Commander",
    starting_life: int = 40,
    max_players: int = 4,
    password: str = "",
    private: bool = False,
    spectators: bool = True,
    turn_timer: int = 0,
) -> dict[str, Any]:
    """Build a CREATE_ROOM message with full settings."""
    return make_message(
        MessageType.CREATE_ROOM,
        room_name=room_name,
        format=format,
        starting_life=starting_life,
        max_players=max_players,
        password=password,
        private=private,
        spectators=spectators,
        turn_timer=turn_timer,
    )


def msg_list_rooms() -> dict[str, Any]:
    """Build a LIST_ROOMS message."""
    return make_message(MessageType.LIST_ROOMS)


def msg_player_ready(room_id: str, ready: bool) -> dict[str, Any]:
    """Toggle player ready status."""
    return make_message(MessageType.PLAYER_READY, room=room_id, ready=ready)


def msg_update_settings(room_id: str, settings: dict[str, Any]) -> dict[str, Any]:
    """Host updates room settings."""
    return make_message(MessageType.UPDATE_SETTINGS, room=room_id, settings=settings)


def msg_start_game(room_id: str) -> dict[str, Any]:
    """Host signals game start."""
    return make_message(MessageType.START_GAME, room=room_id)


# ======================================================================
# Server → Client message builders
# ======================================================================


def msg_snapshot(state_dict: dict[str, Any]) -> dict[str, Any]:
    """Build a SNAPSHOT message with the full game state."""
    return make_message(MessageType.SNAPSHOT, state=state_dict)


def msg_player_joined(
    room_id: str, player_name: str,
) -> dict[str, Any]:
    """Notify room that a player has joined."""
    return make_message(
        MessageType.PLAYER_JOINED,
        room=room_id,
        player_name=player_name,
    )


def msg_player_left(room_id: str, player_name: str) -> dict[str, Any]:
    """Notify room that a player has left."""
    return make_message(
        MessageType.PLAYER_LEFT, room=room_id, player_name=player_name,
    )


def msg_room_list(rooms: list[dict[str, Any]]) -> dict[str, Any]:
    """Send a list of available rooms."""
    return make_message(MessageType.ROOM_LIST, rooms=rooms)


def msg_room_update(room_state: dict[str, Any]) -> dict[str, Any]:
    """Broadcast full room state to all room members."""
    return make_message(MessageType.ROOM_UPDATE, room=room_state)


def msg_game_started(room_id: str) -> dict[str, Any]:
    """Notify all players that the game has started."""
    return make_message(MessageType.GAME_STARTED, room=room_id)


def msg_host_changed(room_id: str, new_host: str) -> dict[str, Any]:
    """Notify room of new host."""
    return make_message(MessageType.HOST_CHANGED, room=room_id, new_host=new_host)


def msg_error(message: str, code: str = "GENERIC") -> dict[str, Any]:
    """Send an error message to the client."""
    return make_message(MessageType.ERROR, message=message, code=code)


# ======================================================================
# Lobby-level message builders
# ======================================================================


def msg_lobby_connect(username: str) -> dict[str, Any]:
    """Client announces itself to the lobby."""
    return make_message(MessageType.LOBBY_CONNECT, username=username)


def msg_lobby_chat(username: str, text: str) -> dict[str, Any]:
    """Lobby-level chat message."""
    return make_message(MessageType.LOBBY_CHAT, username=username, text=text)


def msg_lobby_users(users: list[dict[str, Any]]) -> dict[str, Any]:
    """Server sends the full user list to all lobby clients.

    Each user: {"username": str, "status": "idle"|"in_lobby"|"playing"}
    """
    return make_message(MessageType.LOBBY_USERS, users=users)
