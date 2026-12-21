from unittest.mock import MagicMock

import pytest

from src.backend.services.groq_service import (
    GroqService,
    clean_explanation_text,
    validate_explanation,
)
from src.constants import (
    COACH_PERSONAS,
    DEFAULT_COACH_PERSONA,
    EXPLANATION_MAX_TOKENS,
    EXPLANATION_REASONING_EFFORT,
    EXPLANATION_TEMPERATURE,
    PROVIDERS,
)
from tests.support.fakes import make_openai_client

# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


class _FakeProfile:
    """Mimics the dict-like profile object that ConfigManager.get_active_profile
    returns. The service code only ever calls .get() on it, so this is the
    minimum surface we need."""

    def __init__(self, **kwargs):
        self._data = dict(kwargs)

    def get(self, key, default=None):
        return self._data.get(key, default)


@pytest.fixture
def fake_config(monkeypatch):
    """Replace ConfigManager() inside groq_service with a stub that returns a
    profile we control per-test."""
    profiles = {}
    settings = {}

    def _set(profile, **overrides):
        profiles["current"] = profile
        settings.clear()
        settings.update(overrides)

    def _factory():
        cfg = MagicMock()
        cfg.get_active_profile.return_value = profiles.get(
            "current", _FakeProfile(provider="groq", api_key="", model="")
        )
        cfg.get.side_effect = lambda key, default=None: settings.get(key, default)
        cfg.explain_temperature = settings.get(
            "explain_temperature", EXPLANATION_TEMPERATURE
        )
        cfg.explain_max_tokens = settings.get(
            "explain_max_tokens", EXPLANATION_MAX_TOKENS
        )
        cfg.explain_reasoning_effort = settings.get(
            "explain_reasoning_effort", EXPLANATION_REASONING_EFFORT
        )
        return cfg

    monkeypatch.setattr("src.backend.services.groq_service.ConfigManager", _factory)
    _set(_FakeProfile())  # default: empty profile
    return _set


# ---------------------------------------------------------------------------
# Core service: configuration → client lifecycle
# ---------------------------------------------------------------------------


class TestGroqService:
    """Tests for the openai.OpenAI-based GroqService.

    The earlier iteration of this file exercised a pre-rewrite API
    (groq.Groq + load_dotenv) that no longer exists in the module.
    Those tests are replaced here with coverage of the current
    provider/profile architecture.
    """

    def test_constructs_with_no_profile_does_not_crash(self, fake_config):
        """Constructing the service with a fully empty profile is a no-op:
        the client stays None and no exception escapes."""
        fake_config(_FakeProfile())
        service = GroqService()
        assert service.client is None

    def test_placeholder_key_does_not_create_client(self, fake_config):
        """A 'gsk_…' README placeholder must not be turned into a client."""
        fake_config(
            _FakeProfile(
                provider="groq",
                api_key="<YOUR_GROQ_KEY_HERE>",
                model="llama-3.3-70b-versatile",
            )
        )
        service = GroqService()
        assert service.client is None

    def test_placeholder_xxx_does_not_create_client(self, fake_config):
        fake_config(
            _FakeProfile(
                provider="groq",
                api_key="XXXXXXXX",
                model="llama-3.3-70b-versatile",
            )
        )
        service = GroqService()
        assert service.client is None

    @pytest.mark.parametrize(
        ("provider", "api_key", "model", "expected_key", "expected_url"),
        [
            ("groq", "gsk_real_key", "llama-3.3-70b-versatile", "gsk_real_key", PROVIDERS["groq"]["base_url"]),
            ("openai", "sk-proj-key123", "gpt-4o-mini", "sk-proj-key123", PROVIDERS["openai"]["base_url"]),
            ("lmstudio", "", "", None, PROVIDERS["lmstudio"]["base_url"]),
        ],
    )
    def test_provider_profile_creates_the_right_client(
        self, fake_config, monkeypatch, provider, api_key, model, expected_key, expected_url
    ):
        fake_config(_FakeProfile(provider=provider, api_key=api_key, model=model))
        captured = {}
        monkeypatch.setattr(
            "src.backend.services.groq_service.OpenAI",
            make_openai_client(init_capture=captured),
        )

        service = GroqService()

        assert service.client is not None
        assert captured["base_url"] == expected_url
        if expected_key is not None:
            assert captured["api_key"] == expected_key

    def test_unknown_provider_falls_back_to_custom(self, fake_config, monkeypatch):
        """An unknown provider name is preserved case-insensitively as 'custom'."""
        fake_config(
            _FakeProfile(
                provider="MyLocalLLM",
                api_key="abc",
                model="custom-model",
                base_url="http://example.com/v1/",
            )
        )
        captured = {}

        monkeypatch.setattr(
            "src.backend.services.groq_service.OpenAI",
            make_openai_client(init_capture=captured),
        )
        service = GroqService()
        assert service._provider == "custom"
        # Trailing slash + /chat/completions must be stripped before use.
        assert captured["base_url"] == "http://example.com/v1"

    @pytest.mark.parametrize(
        ("provider", "env_key", "model"),
        [
            ("groq", "GROQ_API_KEY", "llama"),
            ("openai", "OPENAI_API_KEY", "gpt-4o"),
        ],
    )
    def test_env_fallback_used_when_profile_key_empty(
        self, fake_config, monkeypatch, provider, env_key, model
    ):
        fake_config(_FakeProfile(provider=provider, api_key="", model=model))
        monkeypatch.setenv(env_key, "env-key")
        captured = {}
        monkeypatch.setattr(
            "src.backend.services.groq_service.OpenAI",
            make_openai_client(init_capture=captured),
        )

        service = GroqService()

        assert service.client is not None
        assert captured["api_key"] == "env-key"

    def test_configure_replaces_client(self, fake_config, monkeypatch):
        """configure() must rebuild the client with the new settings."""
        fake_config(_FakeProfile(provider="groq", api_key="first", model="m1"))
        captured = []

        class _FakeOpenAI:
            def __init__(self, **kwargs):
                captured.append(kwargs)

        monkeypatch.setattr("src.backend.services.groq_service.OpenAI", _FakeOpenAI)
        service = GroqService()
        assert service.client is not None
        service.configure(provider="groq", api_key="second", model="m2", base_url="")
        assert len(captured) == 2
        assert captured[-1]["api_key"] == "second"

    def test_generate_summary_without_client_returns_error(self, fake_config):
        """Calling generate_summary before any client is configured returns
        the user-visible error string, never raises."""
        fake_config(_FakeProfile())  # nothing configured
        service = GroqService()
        out = service.generate_summary("1. e4 e5", "analysis")
        assert "not configured" in out.lower()

    def test_generate_coach_insights_without_client_returns_error(self, fake_config):
        fake_config(_FakeProfile())
        service = GroqService()
        out = service.generate_coach_insights("stats")
        assert "not configured" in out.lower()

    def test_generate_summary_truncates_huge_pgn(self, fake_config, monkeypatch):
        """A 50k-char PGN must be truncated to ~10k chars before being sent."""
        fake_config(_FakeProfile(provider="groq", api_key="k", model="m"))
        sent = {}

        monkeypatch.setattr(
            "src.backend.services.groq_service.OpenAI",
            make_openai_client(
                reply="Game Comment: ok\n\nSummary:\nshort summary",
                request_capture=sent,
            ),
        )
        service = GroqService()
        huge_pgn = "1. " + ("e4 " * 20_000)
        service.generate_summary(huge_pgn, "analysis")
        # The first user message contains the PGN; it must be < 11000 chars.
        user_msg = sent["messages"][-1]["content"]
        assert "truncated" in user_msg
        assert len(user_msg) < 11_000

    def test_generate_summary_happy_path(self, fake_config, monkeypatch):
        fake_config(_FakeProfile(provider="groq", api_key="k", model="m"))
        sent = {}

        monkeypatch.setattr(
            "src.backend.services.groq_service.OpenAI",
            make_openai_client(
                reply="Game Comment: Sharp\n\nSummary:\nfun game",
                request_capture=sent,
            ),
        )
        service = GroqService()
        out = service.generate_summary("1. e4 e5", "analysis")
        assert "Sharp" in out
        assert sent["model"] == "m"
        assert "1. e4 e5" in sent["messages"][-1]["content"]

    def test_generate_summary_feeds_the_fact_sheet_and_clock_data(self, fake_config, monkeypatch):
        """The dossier is the model's only source of chess facts; it and the
        clock lines must both reach the request."""
        fake_config(_FakeProfile(provider="groq", api_key="k", model="m"))
        sent = {}

        monkeypatch.setattr(
            "src.backend.services.groq_service.OpenAI",
            make_openai_client(
                reply="Game Comment: Sharp\n\nSummary:\nreport",
                request_capture=sent,
            ),
        )
        service = GroqService()
        service.generate_summary(
            "1. e4 e5", "GAME FACTS: accuracy 78.4%", "Avg think time — White: 5.0s"
        )

        user_msg = sent["messages"][-1]["content"]
        assert "GAME FACTS: accuracy 78.4%" in user_msg
        assert "Avg think time — White: 5.0s" in user_msg
        assert "Never invent" in user_msg

    def test_generate_summary_uses_active_catalog_section_labels(
        self, fake_config, monkeypatch, tmp_path
    ):
        """Non-English catalogs drive both the LLM system language and section labels."""
        import json

        from src.i18n import runtime

        (tmp_path / "en").mkdir()
        (tmp_path / "hi").mkdir()
        (tmp_path / "languages.json").write_text(
            json.dumps(
                {
                    "en": {"native": "English", "english": "English", "status": "source"},
                    "hi": {"native": "हिन्दी", "english": "Hindi", "status": "preview"},
                }
            ),
            encoding="utf-8",
        )
        en_coach = {
            "coach.summary.section_game_comment": "Game Comment",
            "coach.summary.section_summary": "Summary",
        }
        hi_coach = {
            "coach.summary.section_game_comment": "खेल टिप्पणी",
            "coach.summary.section_summary": "सारांश",
        }
        (tmp_path / "en" / "coach.json").write_text(json.dumps(en_coach), encoding="utf-8")
        (tmp_path / "hi" / "coach.json").write_text(json.dumps(hi_coach), encoding="utf-8")

        fake_config(_FakeProfile(provider="groq", api_key="k", model="m"))
        sent = {}
        monkeypatch.setattr(
            "src.backend.services.groq_service.OpenAI",
            make_openai_client(reply="ok", request_capture=sent),
        )
        try:
            runtime.set_catalog_root(tmp_path)
            runtime.set_language("hi")
            service = GroqService()
            service.generate_summary("1. e4 e5", "analysis")

            system_msg = sent["messages"][0]["content"]
            user_msg = sent["messages"][-1]["content"]
            assert "Hindi" in system_msg
            assert "### Strengths & Superpowers" not in system_msg
            assert "### Critical Leaks & Blindspots" not in system_msg
            assert "खेल टिप्पणी:" in user_msg
            assert "सारांश:" in user_msg
        finally:
            runtime.set_catalog_root(None)
            runtime.set_language("en")

    def test_generate_coach_insights_preserves_markdown_headings_for_non_english(
        self, fake_config, monkeypatch, tmp_path
    ):
        """Non-English insight prompts keep the parser delimiters in English."""
        import json

        from src.i18n import runtime

        (tmp_path / "en").mkdir()
        (tmp_path / "hi").mkdir()
        (tmp_path / "languages.json").write_text(
            json.dumps(
                {
                    "en": {"native": "English", "english": "English", "status": "source"},
                    "hi": {"native": "हिन्दी", "english": "Hindi", "status": "preview"},
                }
            ),
            encoding="utf-8",
        )
        (tmp_path / "en" / "coach.json").write_text(
            json.dumps({"coach.summary.section_summary": "Summary"}), encoding="utf-8"
        )
        (tmp_path / "hi" / "coach.json").write_text(
            json.dumps({"coach.summary.section_summary": "सारांश"}), encoding="utf-8"
        )

        fake_config(_FakeProfile(provider="groq", api_key="k", model="m"))
        sent = {}
        monkeypatch.setattr(
            "src.backend.services.groq_service.OpenAI",
            make_openai_client(reply="ok", request_capture=sent),
        )
        try:
            runtime.set_catalog_root(tmp_path)
            runtime.set_language("hi")
            service = GroqService()
            service.generate_coach_insights("stats dossier")

            system_msg = sent["messages"][0]["content"]
            assert "Hindi" in system_msg
            assert "### Strengths & Superpowers" in system_msg
            assert "### Critical Leaks & Blindspots" in system_msg
            assert "### Personalized Training Prescription" in system_msg
        finally:
            runtime.set_catalog_root(None)
            runtime.set_language("en")


# ---------------------------------------------------------------------------
# _is_placeholder_key — secret template detection
# ---------------------------------------------------------------------------


class TestIsPlaceholderKey:
    """Unit tests for the placeholder secret detection.

    These cover the patterns the previous implementation missed and the
    ones it already handled, so the detection logic is regression-safe.
    """

    @pytest.mark.parametrize(
        "value",
        [
            "   ",  # whitespace only
            "${GROQ_API_KEY}",  # docker / shell substitution
            "${input:openai_key}",  # 1Password CLI
            "${{ secrets.GROQ_API_KEY }}",  # GitHub Actions
            "<YOUR_KEY_HERE>",  # README placeholder
            "<your-api-key>",  # README placeholder, lower case
            "<YOUR_GROQ_KEY_HERE>",  # README placeholder, specific
            "XXXXXXXX",  # redaction artifact
            "xxxx",  # short redaction artifact
        ],
    )
    def test_placeholder_patterns_are_detected(self, value):
        assert GroqService._is_placeholder_key(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            "gsk_real-looking-key-1234",
            "sk-abc123def456",
            "AIzaSyA-real-google-key",
        ],
    )
    def test_real_keys_are_not_flagged(self, value):
        assert GroqService._is_placeholder_key(value) is False


# ---------------------------------------------------------------------------
# Move explanations: explain_move, _chat hardening, validate_explanation
# ---------------------------------------------------------------------------


def _completion(text: str):
    choice = MagicMock()
    choice.message = MagicMock(content=text)
    completion = MagicMock()
    completion.choices = [choice]
    return completion


class _CapturingClient:
    """Minimal OpenAI-compatible client that records every request."""

    def __init__(self, reply: str = "ok", fail_first: str | None = None):
        self.calls: list[dict] = []
        self.with_options_calls: list[dict] = []
        self._reply = reply
        self._fail_first = fail_first
        outer = self

        class _Completions:
            def create(self, **kwargs):
                outer.calls.append(kwargs)
                if outer._fail_first and len(outer.calls) == 1:
                    raise RuntimeError(outer._fail_first)
                return _completion(outer._reply)

        self.chat = MagicMock()
        self.chat.completions = _Completions()

    def with_options(self, **kwargs):
        self.with_options_calls.append(kwargs)
        return self


@pytest.fixture
def configured_service(fake_config, monkeypatch):
    """Factory: build a GroqService backed by a capturing client."""

    def _make(reply: str = "ok", fail_first: str | None = None, **settings):
        fake_config(
            _FakeProfile(
                provider="groq", api_key="k", model="openai/gpt-oss-120b"
            ),
            **settings,
        )
        client = _CapturingClient(reply=reply, fail_first=fail_first)
        monkeypatch.setattr("src.backend.services.groq_service.OpenAI", lambda **kw: client)
        return GroqService(), client

    return _make


FACTS = "FACT SHEET - single move\n\n- Played: 5...Bxd1 (black)\n- Classification: Blunder"


class TestExplainMove:
    def test_facts_are_sent_verbatim_with_coach_system_prompt(self, configured_service):
        service, client = configured_service("You lost the rook.")
        out = service.explain_move(FACTS, "Blunder")

        assert out == "You lost the rook."
        sent = client.calls[0]
        assert sent["messages"][-1] == {"role": "user", "content": FACTS}
        system = sent["messages"][0]
        assert system["role"] == "system"
        assert "Never invent a move" in system["content"]
        assert "Do NOT use markdown" in system["content"]
        assert "classified as Blunder" in system["content"]

    @pytest.mark.parametrize(
        ("persona", "guidance"),
        [
            ("tactician", "piece safety"),
            ("grandmaster", "pawn majorities"),
            ("socratic", "instructive question"),
            ("roaster", "playful, witty, humorous"),
        ],
    )
    def test_selected_persona_adds_its_guidance(self, configured_service, persona, guidance):
        service, client = configured_service("ok")

        service.explain_move(FACTS, "Blunder", persona=persona)

        system = client.calls[0]["messages"][0]["content"]
        assert COACH_PERSONAS[persona]["label"] in system
        assert guidance in system
        assert "Never invent a move" in system

    def test_unknown_persona_uses_tactician_guidance(self, configured_service):
        service, client = configured_service("ok")

        service.explain_move(FACTS, "Blunder", persona="invalid")

        system = client.calls[0]["messages"][0]["content"]
        assert COACH_PERSONAS[DEFAULT_COACH_PERSONA]["label"] in system
        assert COACH_PERSONAS[DEFAULT_COACH_PERSONA]["prompt"] in system

    def test_missing_persona_defaults_to_tactician(self, configured_service):
        service, client = configured_service("ok")

        service.explain_move(FACTS, "Blunder")

        system = client.calls[0]["messages"][0]["content"]
        assert COACH_PERSONAS[DEFAULT_COACH_PERSONA]["label"] in system

    def test_sacrifice_guidance_is_added_for_brilliant_moves(self, configured_service):
        service, client = configured_service("ok")
        service.explain_move(FACTS, "Brilliant")

        system = client.calls[0]["messages"][0]["content"]
        assert "offered material as intentional" in system

    def test_request_is_bounded_and_unretried(self, configured_service):
        service, client = configured_service()
        service.explain_move(FACTS, "Blunder")

        sent = client.calls[0]
        assert sent["timeout"] == 20.0
        assert sent["max_tokens"] == 1024
        assert sent["temperature"] == 0.3
        assert "reasoning_effort" not in sent
        # retries are a client-level option, applied via with_options
        assert client.with_options_calls == [{"max_retries": 0}]
        assert "max_retries" not in sent

    def test_tuning_settings_reach_the_request(self, configured_service):
        service, client = configured_service(
            explain_temperature=1.1,
            explain_max_tokens=2048,
            explain_reasoning_effort="medium",
        )

        service.explain_move(FACTS, "Blunder")

        sent = client.calls[0]
        assert sent["temperature"] == 1.1
        assert sent["max_tokens"] == 2048
        assert sent["reasoning_effort"] == "medium"

    def test_provider_default_effort_omits_the_parameter(self, configured_service):
        service, client = configured_service(explain_reasoning_effort="")

        service.explain_move(FACTS, "Blunder")

        assert "reasoning_effort" not in client.calls[0]

    def test_invalid_tuning_values_are_clamped(self, configured_service):
        service, client = configured_service(
            explain_temperature=9.0,
            explain_max_tokens=10,
            explain_reasoning_effort="extreme",
        )

        service.explain_move(FACTS, "Blunder")

        sent = client.calls[0]
        assert sent["temperature"] == 2.0
        assert sent["max_tokens"] == 256
        assert "reasoning_effort" not in sent


class TestChatHardening:
    def test_rejected_reasoning_effort_is_not_retried(self, configured_service):
        service, client = configured_service(
            "plain answer", fail_first="Unknown parameter: reasoning_effort"
        )

        out = service._chat("hi", reasoning_effort="low")

        assert "Unknown parameter" in out
        assert len(client.calls) == 1
        assert client.calls[0]["reasoning_effort"] == "low"

    def test_unrelated_failure_is_reported_not_retried(self, configured_service):
        service, client = configured_service(fail_first="connection reset")

        out = service._chat("hi")

        assert out.startswith("Error [RuntimeError]")
        assert len(client.calls) == 1


# ---------------------------------------------------------------------------
# validate_explanation — the hallucination guard (D5)
# ---------------------------------------------------------------------------

ALLOWED_SAN = {"Bxd1", "Nxe5", "Bxf7", "O-O", "O-O-O", "e8=Q", "Qxf7"}
ALLOWED_SQUARES = {"d1", "f7", "e5", "e8", "g1"}


def test_clean_explanation_text_strips_markdown_and_claim_labels():
    raw = (
        "**WHAT WENT WRONG**\n"
        "**VERDICT**\n"
        "18...O-O-O is a blunder.\n\n"
        "## EVIDENCE:\n"
        "- The a7 pawn is loose.\n\n"
        "**MAIN LINE**\n"
        "19.Rxa7 Rfe8 20.Rf5.\n"
    )

    cleaned = clean_explanation_text(raw)

    assert "**" not in cleaned
    assert "##" not in cleaned
    assert "VERDICT" not in cleaned
    assert "EVIDENCE" not in cleaned
    assert "MAIN LINE" not in cleaned
    assert "WHAT WENT WRONG" not in cleaned
    assert "18...O-O-O is a blunder." in cleaned
    assert "19.Rxa7 Rfe8 20.Rf5." in cleaned


class TestValidateExplanation:
    def test_grounded_reply_passes(self):
        reply = (
            "You grabbed the queen on d1 with Bxd1, but that allows the opponent to play "
            "Bxf7. Nxe5 was the move that kept your advantage."
        )
        valid, offending = validate_explanation(reply, ALLOWED_SAN, ALLOWED_SQUARES)
        assert valid is True
        assert offending == []

    @pytest.mark.parametrize(
        ("reply", "expected"),
        [
            # an invented move
            ("You should have played Qh5 instead of Bxd1.", "Qh5"),
            # an invented square
            ("The rook on a8 was the problem, not Bxd1.", "a8"),
            # an invented pawn move that is not a fact square
            ("Simply push d5 and Bxd1 is fine.", "d5"),
        ],
    )
    def test_invented_tokens_are_rejected(self, reply, expected):
        valid, offending = validate_explanation(reply, ALLOWED_SAN, ALLOWED_SQUARES)
        assert valid is False
        assert expected in offending

    @pytest.mark.parametrize(
        "reply",
        [
            "Bxd1 loses because Bxf7+ is coming.",
            "After Bxd1 the reply Bxf7# wins the game.",
            "O-O would have been safer than Bxd1, and O-O-O also works.",
            "Promoting with e8=Q beats Bxd1 here.",
        ],
    )
    def test_check_mate_castling_and_promotion_tokens_are_understood(self, reply):
        """Suffixes (#, +) and castling/promotion SAN must normalise correctly."""
        valid, offending = validate_explanation(reply, ALLOWED_SAN, ALLOWED_SQUARES)
        assert valid is True, f"unexpectedly rejected: {offending}"

    @pytest.mark.parametrize("reply", ["", "   ", "Error [Timeout]: request timed out"])
    def test_empty_or_error_replies_are_invalid(self, reply):
        assert validate_explanation(reply, ALLOWED_SAN, ALLOWED_SQUARES) == (False, [])

    def test_reply_must_cite_a_concrete_anchor_when_one_exists(self):
        generic = "This was the strongest move available in the position."
        assert validate_explanation(
            generic, ALLOWED_SAN, ALLOWED_SQUARES, {"Bxd1", "Nxe5"}
        ) == (False, [])

        concrete = "Bxd1 wins material, but Nxe5 was the move that kept the advantage."
        assert validate_explanation(
            concrete, ALLOWED_SAN, ALLOWED_SQUARES, {"Bxd1", "Nxe5"}
        ) == (True, [])

    def test_better_move_must_be_named_when_one_exists(self):
        reply = "Bxd1 wins material, and the position is lost."
        assert validate_explanation(
            reply,
            ALLOWED_SAN,
            ALLOWED_SQUARES,
            {"Bxd1"},
            required_better="Nxe5",
        ) == (False, [])

        reply = "Bxd1 wins material, but Nxe5 kept the advantage."
        assert validate_explanation(
            reply,
            ALLOWED_SAN,
            ALLOWED_SQUARES,
            {"Bxd1"},
            required_better="Nxe5",
        ) == (True, [])
