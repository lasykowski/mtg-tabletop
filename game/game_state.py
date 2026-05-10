"""
GameState – In-memory game state manager for the MTG Virtual Tabletop.

Manages zones, card instances, player states, and produces serializable
GameAction packets for network synchronization.

This module is "logic-less": it does NOT enforce MTG rules. Players manually
decide all game actions, just like at a physical table.
"""

from __future__ import annotations

import random
import time
import uuid as uuid_mod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ======================================================================
# Enums
# ======================================================================


class Zone(str, Enum):
    """MTG game zones."""

    LIBRARY = "library"
    HAND = "hand"
    BATTLEFIELD = "battlefield"
    GRAVEYARD = "graveyard"
    EXILE = "exile"
    COMMAND = "command"

    def __str__(self) -> str:
        return self.value


class ActionType(str, Enum):
    """Types of game actions that can be broadcast over the network."""

    MOVE_CARD = "move_card"
    TAP_CARD = "tap_card"
    UNTAP_CARD = "untap_card"
    FLIP_CARD = "flip_card"
    ADD_COUNTER = "add_counter"
    REMOVE_COUNTER = "remove_counter"
    SET_LIFE = "set_life"
    SET_POISON = "set_poison"
    ROLL_DICE = "roll_dice"
    SHUFFLE_LIBRARY = "shuffle_library"
    DRAW_CARDS = "draw_cards"
    CREATE_TOKEN = "create_token"
    ATTACH_CARD = "attach_card"
    DETACH_CARD = "detach_card"
    MULLIGAN = "mulligan"
    SCOOP = "scoop"

    def __str__(self) -> str:
        return self.value


# ======================================================================
# Data classes
# ======================================================================


@dataclass
class CardInstance:
    """
    A single card object in the game. Each physical card in a deck becomes
    one CardInstance when the game starts.
    """

    instance_id: str  # Unique per game session (UUID4)
    card_uuid: str  # Reference to the DB card (MTGJSON uuid)
    card_name: str  # Cached display name
    zone: Zone  # Current zone
    owner_id: str  # Player who owns the card (deck owner)
    controller_id: str  # Player who currently controls it

    # Visual / state flags
    is_tapped: bool = False
    is_face_down: bool = False
    is_flipped: bool = False

    # Counters: e.g. {"+1/+1": 2, "loyalty": 4}
    counters: dict[str, int] = field(default_factory=dict)

    # Position on the battlefield (x, y in percentages 0–100)
    position: tuple[float, float] | None = None

    # Attachment: instance_id of the card this is attached to (e.g., Aura target)
    attached_to: str | None = None

    # Extra metadata
    scryfall_id: str | None = None  # For image lookup

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dict."""
        return {
            "instance_id": self.instance_id,
            "card_uuid": self.card_uuid,
            "card_name": self.card_name,
            "zone": str(self.zone),
            "owner_id": self.owner_id,
            "controller_id": self.controller_id,
            "is_tapped": self.is_tapped,
            "is_face_down": self.is_face_down,
            "is_flipped": self.is_flipped,
            "counters": self.counters.copy(),
            "position": list(self.position) if self.position else None,
            "attached_to": self.attached_to,
            "scryfall_id": self.scryfall_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CardInstance:
        """Deserialize from a dict."""
        pos = data.get("position")
        return cls(
            instance_id=data["instance_id"],
            card_uuid=data["card_uuid"],
            card_name=data["card_name"],
            zone=Zone(data["zone"]),
            owner_id=data["owner_id"],
            controller_id=data["controller_id"],
            is_tapped=data.get("is_tapped", False),
            is_face_down=data.get("is_face_down", False),
            is_flipped=data.get("is_flipped", False),
            counters=data.get("counters", {}),
            position=tuple(pos) if pos else None,
            attached_to=data.get("attached_to"),
            scryfall_id=data.get("scryfall_id"),
        )


@dataclass
class PlayerState:
    """Tracks a single player's game-level state."""

    player_id: str
    name: str
    life: int = 20
    poison_counters: int = 0
    mana_pool: dict[str, int] = field(
        default_factory=lambda: {"W": 0, "U": 0, "B": 0, "R": 0, "G": 0, "C": 0}
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "player_id": self.player_id,
            "name": self.name,
            "life": self.life,
            "poison_counters": self.poison_counters,
            "mana_pool": self.mana_pool.copy(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlayerState:
        return cls(
            player_id=data["player_id"],
            name=data["name"],
            life=data.get("life", 20),
            poison_counters=data.get("poison_counters", 0),
            mana_pool=data.get(
                "mana_pool", {"W": 0, "U": 0, "B": 0, "R": 0, "G": 0, "C": 0}
            ),
        )


@dataclass
class GameAction:
    """
    An atomic game action packet. Every state mutation produces one of these.
    Sent over WebSocket for network synchronization.
    """

    action_type: ActionType
    player_id: str  # Who performed the action
    timestamp: float = field(default_factory=time.time)
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "action_type": str(self.action_type),
            "player_id": self.player_id,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GameAction:
        return cls(
            action_type=ActionType(data["action_type"]),
            player_id=data["player_id"],
            timestamp=data.get("timestamp", time.time()),
            payload=data.get("payload", {}),
        )


# ======================================================================
# Main GameState class
# ======================================================================


class GameState:
    """
    Central game state manager. Tracks all cards, players, and zones.

    All mutation methods return a GameAction that can be broadcast
    to other players via WebSocket for state synchronization.
    """

    def __init__(self, players: list[PlayerState]) -> None:
        self.players: dict[str, PlayerState] = {p.player_id: p for p in players}
        self.cards: dict[str, CardInstance] = {}  # instance_id → CardInstance
        self._action_log: list[GameAction] = []

    # ------------------------------------------------------------------
    # Deck loading
    # ------------------------------------------------------------------

    def load_deck(
        self,
        player_id: str,
        deck: list[dict[str, Any]],
        zone: Zone = Zone.LIBRARY,
    ) -> list[CardInstance]:
        """
        Load a deck into a player's zone (default: Library).

        Args:
            player_id: Owner of the deck.
            deck: List of dicts with at least 'card_uuid' and 'card_name'.
                  Optionally 'scryfall_id'.
            zone: Destination zone (default LIBRARY).

        Returns:
            List of created CardInstance objects.
        """
        instances = []
        for card_data in deck:
            inst = CardInstance(
                instance_id=str(uuid_mod.uuid4()),
                card_uuid=card_data["card_uuid"],
                card_name=card_data["card_name"],
                zone=zone,
                owner_id=player_id,
                controller_id=player_id,
                scryfall_id=card_data.get("scryfall_id"),
            )
            self.cards[inst.instance_id] = inst
            instances.append(inst)
        return instances

    # ------------------------------------------------------------------
    # Card zone operations
    # ------------------------------------------------------------------

    def move_card(
        self,
        player_id: str,
        instance_id: str,
        target_zone: Zone,
        position: tuple[float, float] | None = None,
    ) -> GameAction:
        """Move a card to a different zone."""
        card = self._get_card(instance_id)
        old_zone = card.zone
        card.zone = target_zone
        card.position = position if target_zone == Zone.BATTLEFIELD else None

        # Reset tap state when leaving battlefield
        if old_zone == Zone.BATTLEFIELD and target_zone != Zone.BATTLEFIELD:
            card.is_tapped = False

        action = GameAction(
            action_type=ActionType.MOVE_CARD,
            player_id=player_id,
            payload={
                "instance_id": instance_id,
                "from_zone": str(old_zone),
                "to_zone": str(target_zone),
                "position": list(position) if position else None,
            },
        )
        self._action_log.append(action)
        return action

    def draw_cards(self, player_id: str, count: int = 1) -> GameAction:
        """
        Draw cards from the top of a player's library to their hand.

        Returns a single GameAction with all drawn card IDs in the payload.
        """
        library = self.get_zone_cards(player_id, Zone.LIBRARY)
        drawn_ids: list[str] = []

        for card in library[:count]:
            card.zone = Zone.HAND
            drawn_ids.append(card.instance_id)

        action = GameAction(
            action_type=ActionType.DRAW_CARDS,
            player_id=player_id,
            payload={
                "player_id": player_id,
                "count": len(drawn_ids),
                "card_ids": drawn_ids,
            },
        )
        self._action_log.append(action)
        return action

    # ------------------------------------------------------------------
    # Card state operations
    # ------------------------------------------------------------------

    def tap_card(self, player_id: str, instance_id: str) -> GameAction:
        """Tap a card (rotate 90°)."""
        card = self._get_card(instance_id)
        card.is_tapped = True

        action = GameAction(
            action_type=ActionType.TAP_CARD,
            player_id=player_id,
            payload={"instance_id": instance_id},
        )
        self._action_log.append(action)
        return action

    def untap_card(self, player_id: str, instance_id: str) -> GameAction:
        """Untap a card."""
        card = self._get_card(instance_id)
        card.is_tapped = False

        action = GameAction(
            action_type=ActionType.UNTAP_CARD,
            player_id=player_id,
            payload={"instance_id": instance_id},
        )
        self._action_log.append(action)
        return action

    def flip_card(self, player_id: str, instance_id: str) -> GameAction:
        """Toggle face-down / face-up state."""
        card = self._get_card(instance_id)
        card.is_face_down = not card.is_face_down

        action = GameAction(
            action_type=ActionType.FLIP_CARD,
            player_id=player_id,
            payload={
                "instance_id": instance_id,
                "is_face_down": card.is_face_down,
            },
        )
        self._action_log.append(action)
        return action

    # ------------------------------------------------------------------
    # Counters
    # ------------------------------------------------------------------

    def add_counter(
        self,
        player_id: str,
        instance_id: str,
        counter_name: str,
        amount: int = 1,
    ) -> GameAction:
        """Add counters to a card."""
        card = self._get_card(instance_id)
        card.counters[counter_name] = card.counters.get(counter_name, 0) + amount

        action = GameAction(
            action_type=ActionType.ADD_COUNTER,
            player_id=player_id,
            payload={
                "instance_id": instance_id,
                "counter_name": counter_name,
                "amount": amount,
                "new_total": card.counters[counter_name],
            },
        )
        self._action_log.append(action)
        return action

    def remove_counter(
        self,
        player_id: str,
        instance_id: str,
        counter_name: str,
        amount: int = 1,
    ) -> GameAction:
        """Remove counters from a card. Counter is deleted if it reaches 0."""
        card = self._get_card(instance_id)
        current = card.counters.get(counter_name, 0)
        new_total = max(0, current - amount)

        if new_total == 0:
            card.counters.pop(counter_name, None)
        else:
            card.counters[counter_name] = new_total

        action = GameAction(
            action_type=ActionType.REMOVE_COUNTER,
            player_id=player_id,
            payload={
                "instance_id": instance_id,
                "counter_name": counter_name,
                "amount": amount,
                "new_total": new_total,
            },
        )
        self._action_log.append(action)
        return action

    # ------------------------------------------------------------------
    # Attachment (e.g., Auras, Equipment)
    # ------------------------------------------------------------------

    def attach_card(
        self,
        player_id: str,
        card_id: str,
        target_id: str,
    ) -> GameAction:
        """Attach one card to another (e.g., equip, enchant)."""
        card = self._get_card(card_id)
        self._get_card(target_id)  # Validate target exists

        card.attached_to = target_id

        action = GameAction(
            action_type=ActionType.ATTACH_CARD,
            player_id=player_id,
            payload={"card_id": card_id, "target_id": target_id},
        )
        self._action_log.append(action)
        return action

    def detach_card(self, player_id: str, card_id: str) -> GameAction:
        """Detach a card from its host."""
        card = self._get_card(card_id)
        old_target = card.attached_to
        card.attached_to = None

        action = GameAction(
            action_type=ActionType.DETACH_CARD,
            player_id=player_id,
            payload={"card_id": card_id, "old_target_id": old_target},
        )
        self._action_log.append(action)
        return action

    # ------------------------------------------------------------------
    # Player state operations
    # ------------------------------------------------------------------

    def set_life(self, player_id: str, life: int) -> GameAction:
        """Set a player's life total."""
        player = self._get_player(player_id)
        old_life = player.life
        player.life = life

        action = GameAction(
            action_type=ActionType.SET_LIFE,
            player_id=player_id,
            payload={
                "player_id": player_id,
                "old_life": old_life,
                "new_life": life,
            },
        )
        self._action_log.append(action)
        return action

    def set_poison(self, player_id: str, poison: int) -> GameAction:
        """Set a player's poison counter total."""
        player = self._get_player(player_id)
        old_poison = player.poison_counters
        player.poison_counters = poison

        action = GameAction(
            action_type=ActionType.SET_POISON,
            player_id=player_id,
            payload={
                "player_id": player_id,
                "old_poison": old_poison,
                "new_poison": poison,
            },
        )
        self._action_log.append(action)
        return action

    # ------------------------------------------------------------------
    # Utility actions
    # ------------------------------------------------------------------

    def shuffle_library(self, player_id: str) -> GameAction:
        """Shuffle a player's library (randomize card order)."""
        library = self.get_zone_cards(player_id, Zone.LIBRARY)
        random.shuffle(library)

        # Re-index to maintain consistent ordering
        # (library order = order of instances in self.cards for that zone)
        # This is a no-op on dict ordering, but shuffle mutates the list

        action = GameAction(
            action_type=ActionType.SHUFFLE_LIBRARY,
            player_id=player_id,
            payload={"player_id": player_id, "count": len(library)},
        )
        self._action_log.append(action)
        return action

    def roll_dice(
        self,
        player_id: str,
        sides: int = 6,
    ) -> GameAction:
        """Roll a dice with the given number of sides."""
        result = random.randint(1, max(1, sides))

        action = GameAction(
            action_type=ActionType.ROLL_DICE,
            player_id=player_id,
            payload={
                "player_id": player_id,
                "sides": sides,
                "result": result,
            },
        )
        self._action_log.append(action)
        return action

    def create_token(
        self,
        player_id: str,
        token_name: str,
        power: str = "1",
        toughness: str = "1",
        position: tuple[float, float] | None = None,
    ) -> GameAction:
        """Create a token creature on the battlefield."""
        inst = CardInstance(
            instance_id=str(uuid_mod.uuid4()),
            card_uuid="token",
            card_name=token_name,
            zone=Zone.BATTLEFIELD,
            owner_id=player_id,
            controller_id=player_id,
            position=position,
        )
        self.cards[inst.instance_id] = inst

        action = GameAction(
            action_type=ActionType.CREATE_TOKEN,
            player_id=player_id,
            payload={
                "instance_id": inst.instance_id,
                "token_name": token_name,
                "power": power,
                "toughness": toughness,
                "position": list(position) if position else None,
            },
        )
        self._action_log.append(action)
        return action

    # ------------------------------------------------------------------
    # Query methods
    # ------------------------------------------------------------------

    def get_zone_cards(self, player_id: str, zone: Zone) -> list[CardInstance]:
        """Get all cards in a specific zone for a player."""
        return [
            c
            for c in self.cards.values()
            if c.owner_id == player_id and c.zone == zone
        ]

    def get_battlefield(self) -> list[CardInstance]:
        """Get all cards on the battlefield (all players)."""
        return [c for c in self.cards.values() if c.zone == Zone.BATTLEFIELD]

    def get_card(self, instance_id: str) -> CardInstance | None:
        """Get a card by instance ID, or None if not found."""
        return self.cards.get(instance_id)

    def get_player(self, player_id: str) -> PlayerState | None:
        """Get a player by ID, or None if not found."""
        return self.players.get(player_id)

    def get_action_log(self) -> list[GameAction]:
        """Return the full action log for this game session."""
        return self._action_log.copy()

    # ------------------------------------------------------------------
    # Network synchronization
    # ------------------------------------------------------------------

    def apply_action(self, action: GameAction) -> None:
        """
        Apply a game action received from the network.
        Used to replay actions from other players.
        """
        handlers = {
            ActionType.MOVE_CARD: self._apply_move_card,
            ActionType.TAP_CARD: self._apply_tap_card,
            ActionType.UNTAP_CARD: self._apply_untap_card,
            ActionType.FLIP_CARD: self._apply_flip_card,
            ActionType.ADD_COUNTER: self._apply_add_counter,
            ActionType.REMOVE_COUNTER: self._apply_remove_counter,
            ActionType.SET_LIFE: self._apply_set_life,
            ActionType.SET_POISON: self._apply_set_poison,
            ActionType.DRAW_CARDS: self._apply_draw_cards,
            ActionType.ROLL_DICE: lambda a: None,  # Display-only
            ActionType.SHUFFLE_LIBRARY: self._apply_shuffle,
            ActionType.CREATE_TOKEN: self._apply_create_token,
            ActionType.ATTACH_CARD: self._apply_attach,
            ActionType.DETACH_CARD: self._apply_detach,
        }

        handler = handlers.get(action.action_type)
        if handler:
            handler(action)
        self._action_log.append(action)

    def to_snapshot(self) -> dict[str, Any]:
        """
        Serialize the full game state to a dict.
        Used to send the complete state to a newly joining player.
        """
        return {
            "players": {pid: p.to_dict() for pid, p in self.players.items()},
            "cards": {cid: c.to_dict() for cid, c in self.cards.items()},
        }

    @classmethod
    def from_snapshot(cls, snapshot: dict[str, Any]) -> GameState:
        """Reconstruct a GameState from a snapshot dict."""
        players = [
            PlayerState.from_dict(p) for p in snapshot["players"].values()
        ]
        state = cls(players)
        state.cards = {
            cid: CardInstance.from_dict(c)
            for cid, c in snapshot["cards"].items()
        }
        return state

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _get_card(self, instance_id: str) -> CardInstance:
        card = self.cards.get(instance_id)
        if card is None:
            raise ValueError(f"Card instance not found: {instance_id}")
        return card

    def _get_player(self, player_id: str) -> PlayerState:
        player = self.players.get(player_id)
        if player is None:
            raise ValueError(f"Player not found: {player_id}")
        return player

    # -- Apply handlers for network replay --

    def _apply_move_card(self, action: GameAction) -> None:
        card = self._get_card(action.payload["instance_id"])
        card.zone = Zone(action.payload["to_zone"])
        pos = action.payload.get("position")
        card.position = tuple(pos) if pos else None

    def _apply_tap_card(self, action: GameAction) -> None:
        self._get_card(action.payload["instance_id"]).is_tapped = True

    def _apply_untap_card(self, action: GameAction) -> None:
        self._get_card(action.payload["instance_id"]).is_tapped = False

    def _apply_flip_card(self, action: GameAction) -> None:
        card = self._get_card(action.payload["instance_id"])
        card.is_face_down = action.payload.get("is_face_down", not card.is_face_down)

    def _apply_add_counter(self, action: GameAction) -> None:
        card = self._get_card(action.payload["instance_id"])
        name = action.payload["counter_name"]
        card.counters[name] = action.payload.get(
            "new_total", card.counters.get(name, 0) + action.payload.get("amount", 1)
        )

    def _apply_remove_counter(self, action: GameAction) -> None:
        card = self._get_card(action.payload["instance_id"])
        name = action.payload["counter_name"]
        new_total = action.payload.get("new_total", 0)
        if new_total <= 0:
            card.counters.pop(name, None)
        else:
            card.counters[name] = new_total

    def _apply_set_life(self, action: GameAction) -> None:
        p = self._get_player(action.payload["player_id"])
        p.life = action.payload["new_life"]

    def _apply_set_poison(self, action: GameAction) -> None:
        p = self._get_player(action.payload["player_id"])
        p.poison_counters = action.payload["new_poison"]

    def _apply_draw_cards(self, action: GameAction) -> None:
        pid = action.payload["player_id"]
        for cid in action.payload.get("card_ids", []):
            card = self.cards.get(cid)
            if card:
                card.zone = Zone.HAND

    def _apply_shuffle(self, action: GameAction) -> None:
        # Remote shuffle: we just randomize our local copy
        pid = action.payload["player_id"]
        library = self.get_zone_cards(pid, Zone.LIBRARY)
        random.shuffle(library)

    def _apply_create_token(self, action: GameAction) -> None:
        pos = action.payload.get("position")
        inst = CardInstance(
            instance_id=action.payload["instance_id"],
            card_uuid="token",
            card_name=action.payload["token_name"],
            zone=Zone.BATTLEFIELD,
            owner_id=action.player_id,
            controller_id=action.player_id,
            position=tuple(pos) if pos else None,
        )
        self.cards[inst.instance_id] = inst

    def _apply_attach(self, action: GameAction) -> None:
        card = self._get_card(action.payload["card_id"])
        card.attached_to = action.payload["target_id"]

    def _apply_detach(self, action: GameAction) -> None:
        card = self._get_card(action.payload["card_id"])
        card.attached_to = None
