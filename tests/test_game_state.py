"""
Tests for GameState – verifies zone operations, counters, life, dice,
tokens, attachments, and network snapshot serialization.
"""

import pytest

from game.game_state import (
    ActionType,
    CardInstance,
    GameAction,
    GameState,
    PlayerState,
    Zone,
)


# ──────────────────────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────────────────────


@pytest.fixture
def players() -> list[PlayerState]:
    return [
        PlayerState(player_id="p1", name="Alice", life=20),
        PlayerState(player_id="p2", name="Bob", life=20),
    ]


@pytest.fixture
def sample_deck() -> list[dict]:
    """A minimal 5-card deck."""
    return [
        {"card_uuid": f"card-{i}", "card_name": f"Test Card {i}", "scryfall_id": f"sf-{i}"}
        for i in range(1, 6)
    ]


@pytest.fixture
def game(players: list[PlayerState], sample_deck: list[dict]) -> GameState:
    """A GameState with two players, each having a 5-card library."""
    gs = GameState(players)
    gs.load_deck("p1", sample_deck)
    gs.load_deck("p2", sample_deck)
    return gs


# ──────────────────────────────────────────────────────────────
# Tests: Deck loading
# ──────────────────────────────────────────────────────────────


class TestDeckLoading:
    def test_load_deck_creates_instances(self, game: GameState) -> None:
        assert len(game.cards) == 10  # 5 per player

    def test_loaded_cards_in_library(self, game: GameState) -> None:
        p1_library = game.get_zone_cards("p1", Zone.LIBRARY)
        assert len(p1_library) == 5
        assert all(c.zone == Zone.LIBRARY for c in p1_library)

    def test_loaded_cards_have_owner(self, game: GameState) -> None:
        p1_library = game.get_zone_cards("p1", Zone.LIBRARY)
        assert all(c.owner_id == "p1" for c in p1_library)


# ──────────────────────────────────────────────────────────────
# Tests: Drawing cards
# ──────────────────────────────────────────────────────────────


class TestDrawCards:
    def test_draw_moves_to_hand(self, game: GameState) -> None:
        action = game.draw_cards("p1", 2)
        hand = game.get_zone_cards("p1", Zone.HAND)
        library = game.get_zone_cards("p1", Zone.LIBRARY)

        assert len(hand) == 2
        assert len(library) == 3
        assert action.action_type == ActionType.DRAW_CARDS

    def test_draw_returns_card_ids(self, game: GameState) -> None:
        action = game.draw_cards("p1", 3)
        assert len(action.payload["card_ids"]) == 3

    def test_draw_more_than_library(self, game: GameState) -> None:
        """Drawing more cards than available draws all that exist."""
        action = game.draw_cards("p1", 10)
        hand = game.get_zone_cards("p1", Zone.HAND)
        assert len(hand) == 5  # Only 5 available


# ──────────────────────────────────────────────────────────────
# Tests: Moving cards
# ──────────────────────────────────────────────────────────────


class TestMoveCard:
    def test_move_to_battlefield(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        hand = game.get_zone_cards("p1", Zone.HAND)
        card_id = hand[0].instance_id

        action = game.move_card("p1", card_id, Zone.BATTLEFIELD, position=(50.0, 50.0))

        assert action.action_type == ActionType.MOVE_CARD
        card = game.get_card(card_id)
        assert card.zone == Zone.BATTLEFIELD
        assert card.position == (50.0, 50.0)

    def test_move_to_graveyard(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        hand = game.get_zone_cards("p1", Zone.HAND)
        card_id = hand[0].instance_id

        game.move_card("p1", card_id, Zone.GRAVEYARD)
        card = game.get_card(card_id)
        assert card.zone == Zone.GRAVEYARD

    def test_move_from_battlefield_resets_tap(self, game: GameState) -> None:
        """Moving a card off the battlefield untaps it."""
        game.draw_cards("p1", 1)
        hand = game.get_zone_cards("p1", Zone.HAND)
        card_id = hand[0].instance_id

        game.move_card("p1", card_id, Zone.BATTLEFIELD)
        game.tap_card("p1", card_id)
        game.move_card("p1", card_id, Zone.GRAVEYARD)

        card = game.get_card(card_id)
        assert not card.is_tapped

    def test_move_nonexistent_card_raises(self, game: GameState) -> None:
        with pytest.raises(ValueError, match="Card instance not found"):
            game.move_card("p1", "nonexistent-id", Zone.HAND)


# ──────────────────────────────────────────────────────────────
# Tests: Tap / Untap
# ──────────────────────────────────────────────────────────────


class TestTapUntap:
    def test_tap_card(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        card_id = game.get_zone_cards("p1", Zone.HAND)[0].instance_id
        game.move_card("p1", card_id, Zone.BATTLEFIELD)

        action = game.tap_card("p1", card_id)
        card = game.get_card(card_id)

        assert card.is_tapped is True
        assert action.action_type == ActionType.TAP_CARD

    def test_untap_card(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        card_id = game.get_zone_cards("p1", Zone.HAND)[0].instance_id
        game.move_card("p1", card_id, Zone.BATTLEFIELD)
        game.tap_card("p1", card_id)

        action = game.untap_card("p1", card_id)
        card = game.get_card(card_id)

        assert card.is_tapped is False
        assert action.action_type == ActionType.UNTAP_CARD


# ──────────────────────────────────────────────────────────────
# Tests: Counters
# ──────────────────────────────────────────────────────────────


class TestCounters:
    def test_add_counter(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        card_id = game.get_zone_cards("p1", Zone.HAND)[0].instance_id

        action = game.add_counter("p1", card_id, "+1/+1", 3)
        card = game.get_card(card_id)

        assert card.counters["+1/+1"] == 3
        assert action.action_type == ActionType.ADD_COUNTER
        assert action.payload["new_total"] == 3

    def test_add_counter_increments(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        card_id = game.get_zone_cards("p1", Zone.HAND)[0].instance_id

        game.add_counter("p1", card_id, "+1/+1", 2)
        game.add_counter("p1", card_id, "+1/+1", 1)

        card = game.get_card(card_id)
        assert card.counters["+1/+1"] == 3

    def test_remove_counter(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        card_id = game.get_zone_cards("p1", Zone.HAND)[0].instance_id

        game.add_counter("p1", card_id, "loyalty", 4)
        action = game.remove_counter("p1", card_id, "loyalty", 2)

        card = game.get_card(card_id)
        assert card.counters["loyalty"] == 2
        assert action.payload["new_total"] == 2

    def test_remove_counter_to_zero_deletes(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        card_id = game.get_zone_cards("p1", Zone.HAND)[0].instance_id

        game.add_counter("p1", card_id, "+1/+1", 2)
        game.remove_counter("p1", card_id, "+1/+1", 5)  # More than existing

        card = game.get_card(card_id)
        assert "+1/+1" not in card.counters

    def test_multiple_counter_types(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        card_id = game.get_zone_cards("p1", Zone.HAND)[0].instance_id

        game.add_counter("p1", card_id, "+1/+1", 2)
        game.add_counter("p1", card_id, "loyalty", 4)

        card = game.get_card(card_id)
        assert card.counters["+1/+1"] == 2
        assert card.counters["loyalty"] == 4


# ──────────────────────────────────────────────────────────────
# Tests: Player state
# ──────────────────────────────────────────────────────────────


class TestPlayerState:
    def test_set_life(self, game: GameState) -> None:
        action = game.set_life("p1", 15)

        player = game.get_player("p1")
        assert player.life == 15
        assert action.action_type == ActionType.SET_LIFE
        assert action.payload["old_life"] == 20
        assert action.payload["new_life"] == 15

    def test_set_poison(self, game: GameState) -> None:
        action = game.set_poison("p1", 3)

        player = game.get_player("p1")
        assert player.poison_counters == 3
        assert action.action_type == ActionType.SET_POISON

    def test_set_life_nonexistent_player_raises(self, game: GameState) -> None:
        with pytest.raises(ValueError, match="Player not found"):
            game.set_life("nonexistent", 10)


# ──────────────────────────────────────────────────────────────
# Tests: Utility actions
# ──────────────────────────────────────────────────────────────


class TestUtilityActions:
    def test_roll_dice(self, game: GameState) -> None:
        action = game.roll_dice("p1", sides=20)

        assert action.action_type == ActionType.ROLL_DICE
        assert 1 <= action.payload["result"] <= 20
        assert action.payload["sides"] == 20

    def test_roll_dice_default_d6(self, game: GameState) -> None:
        action = game.roll_dice("p1")
        assert 1 <= action.payload["result"] <= 6

    def test_shuffle_library(self, game: GameState) -> None:
        action = game.shuffle_library("p1")
        assert action.action_type == ActionType.SHUFFLE_LIBRARY
        assert action.payload["count"] == 5

    def test_create_token(self, game: GameState) -> None:
        action = game.create_token("p1", "Soldier", power="1", toughness="1", position=(30.0, 40.0))

        assert action.action_type == ActionType.CREATE_TOKEN
        token_id = action.payload["instance_id"]
        token = game.get_card(token_id)

        assert token is not None
        assert token.card_name == "Soldier"
        assert token.zone == Zone.BATTLEFIELD
        assert token.owner_id == "p1"
        assert token.position == (30.0, 40.0)

    def test_flip_card(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        card_id = game.get_zone_cards("p1", Zone.HAND)[0].instance_id

        action = game.flip_card("p1", card_id)
        card = game.get_card(card_id)
        assert card.is_face_down is True

        game.flip_card("p1", card_id)
        assert card.is_face_down is False


# ──────────────────────────────────────────────────────────────
# Tests: Attachments
# ──────────────────────────────────────────────────────────────


class TestAttachments:
    def test_attach_card(self, game: GameState) -> None:
        game.draw_cards("p1", 2)
        hand = game.get_zone_cards("p1", Zone.HAND)
        creature_id = hand[0].instance_id
        aura_id = hand[1].instance_id

        game.move_card("p1", creature_id, Zone.BATTLEFIELD)
        game.move_card("p1", aura_id, Zone.BATTLEFIELD)

        action = game.attach_card("p1", aura_id, creature_id)
        aura = game.get_card(aura_id)

        assert aura.attached_to == creature_id
        assert action.action_type == ActionType.ATTACH_CARD

    def test_detach_card(self, game: GameState) -> None:
        game.draw_cards("p1", 2)
        hand = game.get_zone_cards("p1", Zone.HAND)
        creature_id = hand[0].instance_id
        aura_id = hand[1].instance_id

        game.move_card("p1", creature_id, Zone.BATTLEFIELD)
        game.move_card("p1", aura_id, Zone.BATTLEFIELD)
        game.attach_card("p1", aura_id, creature_id)
        game.detach_card("p1", aura_id)

        aura = game.get_card(aura_id)
        assert aura.attached_to is None


# ──────────────────────────────────────────────────────────────
# Tests: Network serialization
# ──────────────────────────────────────────────────────────────


class TestSerialization:
    def test_action_to_dict(self, game: GameState) -> None:
        action = game.set_life("p1", 18)
        d = action.to_dict()

        assert d["action_type"] == "set_life"
        assert d["player_id"] == "p1"
        assert "timestamp" in d
        assert d["payload"]["new_life"] == 18

    def test_action_roundtrip(self, game: GameState) -> None:
        action = game.set_life("p1", 15)
        d = action.to_dict()
        restored = GameAction.from_dict(d)

        assert restored.action_type == ActionType.SET_LIFE
        assert restored.player_id == "p1"
        assert restored.payload["new_life"] == 15

    def test_snapshot_roundtrip(self, game: GameState) -> None:
        """Full game state can be serialized and restored."""
        game.draw_cards("p1", 2)
        game.set_life("p1", 18)
        game.set_poison("p2", 3)

        snapshot = game.to_snapshot()
        restored = GameState.from_snapshot(snapshot)

        assert len(restored.cards) == len(game.cards)
        assert restored.players["p1"].life == 18
        assert restored.players["p2"].poison_counters == 3

        # Check that cards kept their zones
        p1_hand = restored.get_zone_cards("p1", Zone.HAND)
        assert len(p1_hand) == 2

    def test_card_instance_serialization(self) -> None:
        card = CardInstance(
            instance_id="test-id",
            card_uuid="card-1",
            card_name="Test Card",
            zone=Zone.BATTLEFIELD,
            owner_id="p1",
            controller_id="p1",
            is_tapped=True,
            counters={"+1/+1": 3},
            position=(25.0, 75.0),
        )
        d = card.to_dict()
        restored = CardInstance.from_dict(d)

        assert restored.instance_id == "test-id"
        assert restored.zone == Zone.BATTLEFIELD
        assert restored.is_tapped is True
        assert restored.counters["+1/+1"] == 3
        assert restored.position == (25.0, 75.0)

    def test_action_log(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        game.set_life("p1", 18)
        game.roll_dice("p1", 6)

        log = game.get_action_log()
        assert len(log) == 3
        assert log[0].action_type == ActionType.DRAW_CARDS
        assert log[1].action_type == ActionType.SET_LIFE
        assert log[2].action_type == ActionType.ROLL_DICE


# ──────────────────────────────────────────────────────────────
# Tests: apply_action (network replay)
# ──────────────────────────────────────────────────────────────


class TestApplyAction:
    def test_apply_set_life(self, game: GameState) -> None:
        """Replaying a SET_LIFE action from the network."""
        action = GameAction(
            action_type=ActionType.SET_LIFE,
            player_id="p1",
            payload={"player_id": "p1", "old_life": 20, "new_life": 15},
        )
        game.apply_action(action)
        assert game.players["p1"].life == 15

    def test_apply_tap(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        card_id = game.get_zone_cards("p1", Zone.HAND)[0].instance_id

        action = GameAction(
            action_type=ActionType.TAP_CARD,
            player_id="p1",
            payload={"instance_id": card_id},
        )
        game.apply_action(action)
        assert game.get_card(card_id).is_tapped is True

    def test_apply_move_card(self, game: GameState) -> None:
        game.draw_cards("p1", 1)
        card_id = game.get_zone_cards("p1", Zone.HAND)[0].instance_id

        action = GameAction(
            action_type=ActionType.MOVE_CARD,
            player_id="p1",
            payload={
                "instance_id": card_id,
                "from_zone": "hand",
                "to_zone": "battlefield",
                "position": [50.0, 50.0],
            },
        )
        game.apply_action(action)
        card = game.get_card(card_id)
        assert card.zone == Zone.BATTLEFIELD
        assert card.position == (50.0, 50.0)
