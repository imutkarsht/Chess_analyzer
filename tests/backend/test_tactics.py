"""
Unit tests for tactics analysis: hanging piece detection, game phase classification,
and advantage conversion tracking.
"""

import chess

from src.backend.analysis.tactics import (
    analyze_game_tactics,
    classify_game_phase,
    confirm_facts,
    detect_candidates,
    get_hanging_pieces,
)
from src.backend.analysis.tactics.contexts import build_contexts


def test_hanging_piece_undefended():
    """Test that an undefended piece under attack is detected as hanging."""
    # 1. e4 e5 2. Nf3 (Nf3 attacks undefended e5)
    board = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2")
    hanging = get_hanging_pieces(board, chess.BLACK)
    hanging_sqs = [h["square"] for h in hanging]
    assert "e5" in hanging_sqs
    e5_item = next(h for h in hanging if h["square"] == "e5")
    assert e5_item["is_undefended"] is True
    assert e5_item["piece_name"] == "pawn"


def test_hanging_piece_attacked_by_lesser_value():
    """Test that a defended Queen attacked by a lower-value Bishop is detected as hanging."""
    # Queen on d4 defended by pawn on c3, but attacked by Bishop on b6
    board = chess.Board("rn1qk1nr/ppp1bppp/1b6/8/3q4/2P5/PP2PPPP/RNB1KBNR w KQkq - 0 5")
    hanging = get_hanging_pieces(board, chess.BLACK)
    hanging_sqs = [h["square"] for h in hanging]
    assert "d4" in hanging_sqs
    d4_item = next(h for h in hanging if h["square"] == "d4")
    assert d4_item["attacked_by_lesser"] is True
    assert d4_item["piece_name"] == "queen"


def test_defended_equal_exchange_not_hanging():
    """Test that an equally defended piece attacked by equal value is NOT hanging."""
    # Knight on d4 defended by pawn c3, attacked by Knight on c6
    board = chess.Board("r1bqkb1r/pppp1ppp/2n5/8/3N4/2P5/PPP1PPPP/R1BQKB1R w KQkq - 1 5")
    hanging = get_hanging_pieces(board, chess.WHITE)
    hanging_sqs = [h["square"] for h in hanging]
    # d4 is defended by c3 (1 defender) and attacked by c6 (1 attacker of equal value) -> not hanging
    assert "d4" not in hanging_sqs


def test_king_never_marked_hanging():
    """Test that King in check is NOT classified as a hanging piece."""
    # White king in check from Queen on e8 to e1
    board = chess.Board("4q3/8/8/8/8/8/8/4K3 w - - 0 1")
    hanging = get_hanging_pieces(board, chess.WHITE)
    assert len(hanging) == 0


def test_classify_game_phase_opening():
    """Test opening phase classification."""
    board = chess.Board()
    assert classify_game_phase(board, ply=4, is_book_move=True) == "opening"
    assert classify_game_phase(board, ply=10, is_book_move=False) == "opening"


def test_classify_game_phase_endgame():
    """Test endgame phase classification."""
    # Rook endgame with no queens
    board = chess.Board("8/4k3/8/8/8/4K3/4R3/4r3 w - - 0 1")
    assert classify_game_phase(board, ply=50, is_book_move=False) == "endgame"


def test_classify_game_phase_middlegame():
    """Test middlegame phase classification."""
    # Position out of book with queens and minor pieces
    board = chess.Board("r1bq1rk1/pp2bppp/2n1pn2/2pp4/2PP4/2N1PN2/PP2BPPP/R1BQ1RK1 w - - 4 8")
    assert classify_game_phase(board, ply=22, is_book_move=False) == "middlegame"


def test_analyze_game_tactics_advantage_conversion():
    """Test that advantage conversion and brilliancy tracking work correctly."""
    moves_data = [
        {
            "ply": 1,
            "move_number": 1,
            "san": "e4",
            "uci": "e2e4",
            "fen_before": chess.STARTING_FEN,
            "eval_before_cp": 20,
            "win_chance_before": 0.52,
            "win_chance_after": 0.53,
            "classification": "Best",
            "is_book_move": True,
        },
        {
            "ply": 2,
            "move_number": 1,
            "san": "e5",
            "uci": "e7e5",
            "fen_before": "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
            "eval_before_cp": 20,
            "win_chance_before": 0.47,
            "win_chance_after": 0.48,
            "classification": "Best",
            "is_book_move": True,
        },
        {
            "ply": 3,
            "move_number": 2,
            "san": "Qh5",
            "uci": "d1h5",
            "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 1 2",
            "eval_before_cp": 350,  # Winning advantage
            "win_chance_before": 0.85,
            "win_chance_after": 0.88,
            "classification": "Brilliant",
            "explanation": "Sacrificial tactical strike",
            "is_book_move": False,
        },
    ]

    tactics = analyze_game_tactics(moves_data, user_color="white", result="1-0")

    # Adv metrics
    adv = tactics["advantage_metrics"]
    assert adv["had_winning_advantage"] is True
    assert adv["converted_advantage"] is True
    assert adv["choked_advantage"] is False
    assert adv["thrown_losses"] is False
    assert adv["squandered_draws"] is False
    assert adv["had_losing_position"] is False
    assert adv["comeback_drawn_or_won"] is False

    # Brilliancies
    brilliancies = tactics["brilliancies"]
    assert len(brilliancies) == 1
    assert brilliancies[0]["san"] == "Qh5"
    assert brilliancies[0]["classification"] == "Brilliant"

    # Phase accuracies
    phase_acc = tactics["phase_accuracies"]
    assert phase_acc["opening"] is not None


def test_advantage_thrown_loss_and_comeback_win():
    """Test advantage metrics for thrown loss (+3.0 lost) and comeback win (-3.0 won)."""
    # 1. Thrown Loss: White was at +400 cp but lost (result 0-1)
    moves_thrown = [
        {
            "ply": 0,
            "san": "e4",
            "fen_before": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            "eval_before_cp": 400,
            "win_chance_before": 0.90,
            "win_chance_after": 0.90,
            "classification": "Best",
            "is_book_move": False,
        }
    ]
    tactics_thrown = analyze_game_tactics(moves_thrown, user_color="white", result="0-1")
    adv_t = tactics_thrown["advantage_metrics"]
    assert adv_t["had_winning_advantage"] is True
    assert adv_t["converted_advantage"] is False
    assert adv_t["choked_advantage"] is True
    assert adv_t["thrown_losses"] is True
    assert adv_t["squandered_draws"] is False

    # 2. Comeback Win: White was at -450 cp but won (result 1-0)
    moves_comeback = [
        {
            "ply": 0,
            "san": "e4",
            "fen_before": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            "eval_before_cp": -450,
            "win_chance_before": 0.05,
            "win_chance_after": 0.05,
            "classification": "Best",
            "is_book_move": False,
        }
    ]
    tactics_cb = analyze_game_tactics(moves_comeback, user_color="white", result="1-0")
    adv_cb = tactics_cb["advantage_metrics"]
    assert adv_cb["had_losing_position"] is True
    assert adv_cb["comeback_drawn_or_won"] is True
    assert adv_cb["comeback_wins"] is True
    assert adv_cb["comeback_draws"] is False
    assert adv_cb["lost_deficit"] is False


def test_pinned_defender_cannot_protect():
    """Test that a piece whose only defender is pinned to the King is detected as hanging."""
    # White King on h1, Pawn on g2 pinned by Black Bishop on b7.
    # White Knight on h3 is attacked by Black Queen on h8.
    # The pawn on g2 cannot legally capture on h3 because it is pinned along the long diagonal.
    board = chess.Board("7q/1b6/8/8/8/7N/6P1/7K w - - 0 1")
    hanging = get_hanging_pieces(board, chess.WHITE)
    hanging_sqs = [h["square"] for h in hanging]
    assert "h3" in hanging_sqs


def test_defended_pawn_attacked_by_higher_piece_not_hanging():
    """Test that a defended pawn attacked by higher-value pieces is NOT classified as hanging."""
    # White pawn on e4 defended by pawn on d3 (1 defender).
    # Attacked by Black Knight on f6 and Black Bishop on c5 (2 attackers of value 3).
    # Since min attacker value (3) > piece value (1), Black cannot profitably take, so e4 is safe.
    board = chess.Board("r1bqk2r/pppp1ppp/2n2n2/2b5/4P3/3P4/PPP2PPP/RNBQKBNR w KQkq - 1 5")
    hanging = get_hanging_pieces(board, chess.WHITE)
    hanging_sqs = [h["square"] for h in hanging]
    assert "e4" not in hanging_sqs


def test_sacrifices_and_best_moves_never_marked_hanging():
    """Test that intentional piece sacrifices and top engine moves are not counted as hung pieces."""
    # User plays Bxh7+ (Bxf7 or Bxh7) classified as Brilliant or Best move
    moves_data = [
        {
            "ply": 1,
            "move_number": 1,
            "san": "Bxh7+",
            "uci": "d3h7",
            # Position where Bishop on h7 is attacked by Black King on g8 and undefended
            "fen_before": "r1bq1rk1/pppp1ppp/2n5/4p3/4P3/3B4/PPP2PPP/RNBQK2R w KQ - 0 6",
            "eval_before_cp": 250,
            "win_chance_before": 0.75,
            "win_chance_after": 0.85,
            "classification": "Brilliant",
            "explanation": "Brilliant greek gift sacrifice",
            "is_book_move": False,
        }
    ]
    tactics = analyze_game_tactics(moves_data, user_color="white", result="1-0")
    h_metrics = tactics["hanging_metrics"]
    assert h_metrics["total_hung"] == 0
    assert h_metrics["hanging_blunders"] == 0


def test_opp_hanging_captured_good_vs_trap():
    """Test that capturing an opponent hanging piece counts only when sound, not when blundering into a trap."""
    # 1. Sound capture
    sound_capture = [
        {
            "ply": 1,
            "move_number": 1,
            "san": "Qxf7+",
            "uci": "d1f7",
            # Black pawn on f7 is hanging and undefended
            "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 1",
            "eval_before_cp": 50,
            "win_chance_before": 0.55,
            "win_chance_after": 0.65,
            "classification": "Best",
            "is_book_move": False,
        }
    ]
    tactics = analyze_game_tactics(sound_capture, user_color="white", result="1-0")
    assert tactics["hanging_metrics"]["opponent_hanging_captured"] == 0
    # e5 was hanging on board_before (from standard undefended pawn) or e5 pawn
    # User captured on f7 which wasn't hanging, but let's test capturing e5:
    sound_capture_e5 = [
        {
            "ply": 1,
            "move_number": 1,
            "san": "Nxe5",
            "uci": "f3e5",
            # Black pawn on e5 is hanging and undefended
            "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 1 2",
            "eval_before_cp": 100,
            "win_chance_before": 0.60,
            "win_chance_after": 0.65,
            "classification": "Best",
            "is_book_move": False,
        }
    ]
    tactics_e5 = analyze_game_tactics(sound_capture_e5, user_color="white", result="1-0")
    assert tactics_e5["hanging_metrics"]["opponent_hanging_captured"] == 1
    assert tactics_e5["hanging_metrics"]["captured_by_piece"]["pawn"] == 1


def test_detect_tactical_motifs():
    """Test detection of forks, pins, and discovered attacks."""
    from src.backend.analysis.tactics import detect_tactical_motifs

    # 1. Knight fork on c7 attacking e8 (King) and a8 (Rook), protected by Bd6
    board_b = chess.Board("r3k3/1p6/3B4/1N6/8/8/8/4K3 w - - 0 1")
    move_fork = chess.Move.from_uci("b5c7")
    board_a = board_b.copy()
    board_a.push(move_fork)
    motifs_fork = detect_tactical_motifs(board_b, board_a, move_fork, chess.WHITE)
    assert "fork" in motifs_fork

    # 2. Pin: Bishop moving to b5 pins Knight on c6 to King on e8 (d7 is vacant)
    board_pin_b = chess.Board("r1bqkbnr/pp2pppp/2n5/3p4/4P3/8/PPPPBPPP/RNBQK1NR w KQkq - 0 4")
    move_pin = chess.Move.from_uci("e2b5")
    board_pin_a = board_pin_b.copy()
    board_pin_a.push(move_pin)
    motifs_pin = detect_tactical_motifs(board_pin_b, board_pin_a, move_pin, chess.WHITE)
    assert "pin" in motifs_pin

    # 3. Discovered Check: Rook on e1, Knight on e4 moves away giving check from Rook
    board_disc_b = chess.Board("4k3/8/8/8/4N3/8/8/4R2K w - - 0 1")
    move_disc = chess.Move.from_uci("e4f6")
    board_disc_a = board_disc_b.copy()
    board_disc_a.push(move_disc)
    motifs_disc = detect_tactical_motifs(board_disc_b, board_disc_a, move_disc, chess.WHITE)
    assert "discovered_attack" in motifs_disc


def test_drill_down_details_in_tactics():
    """Test that analyze_game_tactics populates drill-down detail lists."""
    moves_data = [
        # Move 1: White blunders and hangs a bishop (e2 cleared so Ba6 is legal)
        {
            "ply": 1,
            "move_number": 1,
            "san": "Ba6",
            "uci": "f1a6",
            "fen_before": "rnbqkbnr/pppppppp/8/8/8/8/PPPP1PPP/RNBQKBNR w KQkq - 0 1",
            "fen_after": "rnbqkbnr/pppppppp/B7/8/8/8/PPPP1PPP/RNBQK1NR b KQkq - 0 1",
            "eval_before_cp": 50,
            "eval_after_cp": -200,
            "win_chance_before": 0.55,
            "win_chance_after": 0.30,
            "classification": "Blunder",
            "is_book_move": False,
        },
        # Move 2: Opponent move
        {
            "ply": 2,
            "move_number": 1,
            "san": "e5",
            "uci": "e7e5",
            "fen_before": "rnbqkbnr/pppppppp/B7/8/8/8/PPPP1PPP/RNBQK1NR b KQkq - 0 1",
            "fen_after": "rnbqkbnr/pppp1ppp/B7/4p3/8/8/PPPP1PPP/RNBQK1NR w KQkq - 0 2",
            "eval_before_cp": -200,
            "win_chance_before": 0.30,
            "win_chance_after": 0.30,
            "classification": "Best",
            "is_book_move": False,
        },
    ]

    tactics = analyze_game_tactics(moves_data, user_color="white", result="0-1")
    assert "blunders_details" in tactics
    assert len(tactics["blunders_details"]) == 1
    blunder = tactics["blunders_details"][0]
    assert blunder["san"] == "Ba6"
    assert blunder["ply"] == 1
    assert blunder["eval_before_cp"] == 50
    assert blunder["eval_after_cp"] == -200
    assert blunder["eval_drop"] == 250
    assert blunder["wp_drop"] == 0.25

    assert "hung_pieces_details" in tactics
    assert len(tactics["hung_pieces_details"]) == 1
    hang = tactics["hung_pieces_details"][0]
    assert hang["piece_name"] == "bishop"
    assert hang["square"] == "a6"
    assert hang["ply"] == 1
    assert hang["san"] == "Ba6"


def test_routine_exchange_not_flagged_as_hanging_or_captured():
    """
    Test that routine captures and equal piece trades are NOT classified
    as hanging pieces or opponent hanging pieces captured.
    """
    # Position: White has Knight on c3, Black has Knight on d5.
    # Black plays 1... Nxc3, capturing White's Knight.
    # White plays 2. bxc3, recapturing Black's Knight.
    fen_start = "r1bqk2r/ppp1bppp/8/3n4/8/2N2N2/PPPPQPPP/R1B1KB1R b KQkq - 1 5"
    board_b = chess.Board(fen_start)
    move_black = chess.Move.from_uci("d5c3")
    board_after_black = board_b.copy()
    board_after_black.push(move_black)

    move_white = chess.Move.from_uci("b2c3")
    board_after_white = board_after_black.copy()
    board_after_white.push(move_white)

    moves_data = [
        {
            "ply": 10,
            "move_number": 5,
            "san": "Nxc3",
            "uci": "d5c3",
            "fen_before": board_b.fen(),
            "fen_after": board_after_black.fen(),
            "classification": "Best",
            "is_book_move": False,
        },
        {
            "ply": 11,
            "move_number": 6,
            "san": "bxc3",
            "uci": "b2c3",
            "fen_before": board_after_black.fen(),
            "fen_after": board_after_white.fen(),
            "classification": "Best",
            "is_book_move": False,
        },
    ]

    # White's perspective: White recaptures with bxc3
    tactics_white = analyze_game_tactics(moves_data, user_color="white", result="1-0")
    assert tactics_white["hanging_metrics"]["opponent_hanging_captured"] == 0
    assert len(tactics_white["opp_captured_details"]) == 0
    assert tactics_white["hanging_metrics"]["total_hung"] == 0
    assert len(tactics_white["hung_pieces_details"]) == 0

    # Black's perspective: Black took White's knight on c3
    tactics_black = analyze_game_tactics(moves_data, user_color="black", result="0-1")
    assert tactics_black["hanging_metrics"]["total_hung"] == 0
    assert len(tactics_black["hung_pieces_details"]) == 0


def test_best_move_does_not_report_a_missed_hanging_piece():
    """A best move is not a missed tactic, even if another piece is loose."""
    moves_data = [
        {
            "ply": 0,
            "move_number": 1,
            "san": "Qd2",
            "uci": "d1d2",
            "fen_before": "4k3/8/8/3p4/8/8/8/3Q2K1 w - - 0 1",
            "eval_before_cp": 50,
            "eval_after_cp": 50,
            "win_chance_before": 0.55,
            "win_chance_after": 0.55,
            "classification": "Best",
            "is_book_move": False,
        }
    ]

    tactics = analyze_game_tactics(moves_data, user_color="white", result="1-0")

    assert tactics["missed_tactics_details"] == []
    assert tactics["tactical_roles"]["hanging_piece"]["missed"] == 0


def test_blunder_still_reports_a_missed_hanging_piece():
    """A real miss on a bad move is still recorded."""
    moves_data = [
        {
            "ply": 0,
            "move_number": 1,
            "san": "Qd2",
            "uci": "d1d2",
            "fen_before": "4k3/8/8/3p4/8/8/8/3Q2K1 w - - 0 1",
            "eval_before_cp": 50,
            "eval_after_cp": -100,
            "win_chance_before": 0.55,
            "win_chance_after": 0.40,
            "classification": "Blunder",
            "is_book_move": False,
        }
    ]

    tactics = analyze_game_tactics(moves_data, user_color="white", result="0-1")

    missed = tactics["missed_tactics_details"]
    assert any(item.get("missed_square") == "d5" for item in missed)
    assert tactics["tactical_roles"]["hanging_piece"]["missed"] == 1


def test_mating_move_does_not_report_a_missed_hanging_piece():
    """Delivering mate is never a missed hanging capture."""
    moves_data = [
        {
            "ply": 0,
            "move_number": 1,
            "san": "Re8#",
            "uci": "e1e8",
            "fen_before": "n5k1/5ppp/2B5/8/8/8/8/4R1K1 w - - 0 1",
            "eval_before_cp": 500,
            "eval_after_mate": 1,
            "win_chance_before": 0.99,
            "win_chance_after": 1.0,
            "classification": "Best",
            "is_book_move": False,
        }
    ]

    tactics = analyze_game_tactics(moves_data, user_color="white", result="1-0")

    assert tactics["missed_tactics_details"] == []
    assert tactics["tactical_roles"]["hanging_piece"]["missed"] == 0


def test_confirmation_preserves_the_chess_evidence():
    """Confirming a tactic keeps the line/pattern, not the validation reason."""
    before = chess.Board(
        "r1bqkbnr/pp2pppp/2n5/3p4/4P3/8/PPPPBPPP/RNBQK1NR w KQkq - 0 4"
    )
    move = chess.Move.from_uci("e2b5")
    after = before.copy(stack=False)
    after.push(move)

    facts = [
        fact
        for fact in detect_candidates(before, after, move, chess.WHITE)
        if fact.motif == "pin"
    ]
    confirmed = confirm_facts(
        facts, after, engine_pv=["d5e4", "b5c6"], board_before=before
    )
    pin = next(fact for fact in confirmed if fact.motif == "pin")

    assert pin.is_confirmed
    assert pin.evidence == "line b5-c6-e8"


def test_unanalyzed_move_context_uses_neutral_win_chances():
    """Stored moves can have ``None`` win chances; contexts must not crash."""
    contexts = build_contexts(
        [
            {
                "ply": 0,
                "san": "e4",
                "uci": "e2e4",
                "fen_before": chess.STARTING_FEN,
                "win_chance_before": None,
                "win_chance_after": None,
            }
        ],
        is_user_white=True,
    )

    context = contexts[0]
    assert context is not None
    assert context.player_wp_before == 0.5
    assert context.player_wp_after == 0.5
    assert context.wp_drop == 0.0


def test_exchange_sacrifice_requires_the_best_move_and_reports_net_material():
    """An inferior exchange sac is a concession; a real one reports net cost."""
    before = chess.Board("r2k4/pp1bnppp/3R4/2Pn4/8/8/P1P2PPP/3R2K1 w - - 0 23")
    move = chess.Move.from_uci("d6d7")
    after = before.copy(stack=False)
    after.push(move)

    excellent = detect_candidates(
        before, after, move, chess.WHITE, classification="Excellent"
    )
    assert not any(fact.motif == "sacrifice" for fact in excellent)

    best = detect_candidates(before, after, move, chess.WHITE, classification="Best")
    sacrifice = next(fact for fact in best if fact.motif == "sacrifice")
    assert sacrifice.evidence == "rook for bishop · 2 points invested"


def test_vacuous_pawn_pin_is_not_reported():
    """A pawn whose only move stays on the line is not tactically pinned."""
    before = chess.Board(
        "r2r2k1/1ppqppbp/p1n2np1/3p1b2/3PPB2/P1NB1N1P/1PP2PP1/R2QR1K1 b - - 0 14"
    )
    move = chess.Move.from_uci("d5e4")
    after = before.copy(stack=False)
    after.push(move)

    facts = detect_candidates(before, after, move, chess.BLACK, classification="Best")

    assert not any(fact.motif == "pin" for fact in facts)


def test_enrich_summary_with_tactics_matches_standalone_analysis():
    """Shared board/position cache across White+Black matches standalone analysis."""
    from src.backend.analysis.tactics.enrichment import enrich_summary_with_tactics

    moves_data = [
        {
            "ply": 1,
            "move_number": 1,
            "san": "e4",
            "uci": "e2e4",
            "fen_before": chess.STARTING_FEN,
            "win_chance_before": 0.52,
            "win_chance_after": 0.53,
            "classification": "Best",
        },
        {
            "ply": 2,
            "move_number": 1,
            "san": "e5",
            "uci": "e7e5",
            "fen_before": "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
            "win_chance_before": 0.53,
            "win_chance_after": 0.52,
            "classification": "Best",
        },
        {
            "ply": 3,
            "move_number": 2,
            "san": "Qh5",
            "uci": "d1h5",
            "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 1 2",
            "win_chance_before": 0.52,
            "win_chance_after": 0.35,
            "classification": "Blunder",
        },
        {
            "ply": 4,
            "move_number": 2,
            "san": "Nc6",
            "uci": "b8c6",
            "fen_before": "rnbqkbnr/pppp1ppp/8/4p2Q/4P3/8/PPPP1PPP/RNB1KBNR b KQkq - 2 2",
            "win_chance_before": 0.35,
            "win_chance_after": 0.55,
            "classification": "Miss",
        },
    ]

    _, shared_w, shared_b = enrich_summary_with_tactics({}, moves_data, "1-0", "Blitz")
    assert shared_w == analyze_game_tactics(moves_data, "white", "1-0", "Blitz")
    assert shared_b == analyze_game_tactics(moves_data, "black", "1-0", "Blitz")
