import json
from unittest.mock import AsyncMock, Mock, patch

import pytest

from app.schemas.ollama_schemas import (
    CompetitorsOutput,
    FeasibilityOutput,
    RefineOutput,
    RegulatoryOutput,
    RiskRegisterOutput,
    SwotOutput,
    UnitEconomicsOutput,
    ValuePropositionCanvasOutput,
    Verdict,
    validate_ollama_output,
)
from app.services.ollama_client import OllamaClient, OllamaError
from app.services.prompt_templates import (
    PromptTemplate,
    get_base_prompt,
    get_competitors_prompt,
    get_feasibility_prompt,
    get_prompt_template,
    get_refine_prompt,
)
from app.utils.markdown import render_markdown_safe, render_markdown_to_text


class TestOllamaClient:
    @pytest.fixture
    def client(self):
        return OllamaClient(base_url="http://localhost:11434", timeout=30.0)

    @pytest.mark.asyncio
    async def test_list_models(self, client):
        mock_response = Mock()
        mock_response.json.return_value = {
            "models": [
                {"name": "llama3:8b", "modified_at": "2024-01-01", "size": 4000000000},
                {"name": "mistral:7b", "modified_at": "2024-01-02", "size": 3000000000},
            ]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "get", return_value=mock_response):
            models = await client.list_models()
            assert len(models) == 2
            assert models[0]["name"] == "llama3:8b"

    @pytest.mark.asyncio
    async def test_generate_success(self, client):
        mock_response = Mock()
        mock_response.json.return_value = {
            "response": '{"elevator_pitch": "Test", "target_audience": "Devs", "core_value_proposition": "Speed", "monetization_strategy": "SaaS"}',
            "done": True,
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.generate(
                model="llama3:8b",
                prompt="Test prompt",
                system="System prompt",
                format="json",
            )
            assert "response" in result
            assert result["done"] is True

    @pytest.mark.asyncio
    async def test_generate_error(self, client):
        with patch.object(
            client._client, "post", side_effect=Exception("Connection failed")
        ):
            with pytest.raises(Exception):
                await client.generate(model="llama3:8b", prompt="Test")

    def test_generate_sync(self, client):
        import httpx as _httpx

        mock_response = Mock()
        mock_response.json.return_value = {"response": "test", "done": True}
        mock_response.raise_for_status = Mock()
        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=False)
        mock_client.post = Mock(return_value=mock_response)
        with patch.object(_httpx, "Client", return_value=mock_client):
            result = client.generate_sync(model="llama3:8b", prompt="Test")
            assert result == {"response": "test", "done": True}
            assert mock_client.post.call_args.kwargs["json"]["model"] == "llama3:8b"

    def test_generate_sync_twice_no_loop_error(self, client):
        """Regression: reusing one client across calls must not hit a
        closed event loop (prod: strict-retry second call died)."""
        import httpx as _httpx

        mock_response = Mock()
        mock_response.json.return_value = {"response": "{}", "done": True}
        mock_response.raise_for_status = Mock()
        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=False)
        mock_client.post = Mock(return_value=mock_response)
        with patch.object(_httpx, "Client", return_value=mock_client):
            client.generate_sync(model="llama3:8b", prompt="first")
            result = client.generate_sync(model="llama3:8b", prompt="second")
            assert result["done"] is True
            assert mock_client.post.call_count == 2

    def test_generate_sync_http_error_carries_body(self, client):
        import httpx as _httpx

        from app.services.ollama_client import OllamaError

        request = Mock()
        response = Mock()
        response.status_code = 404
        response.reason_phrase = "Not Found"
        response.text = '{"error": "model \'x\' not found"}'
        err = _httpx.HTTPStatusError("404", request=request, response=response)
        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=False)
        mock_client.post = Mock(side_effect=err)
        with patch.object(_httpx, "Client", return_value=mock_client):
            with pytest.raises(OllamaError) as exc_info:
                client.generate_sync(model="x", prompt="Test")
            assert exc_info.value.status_code == 404
            assert "not found" in exc_info.value.response_body

    @pytest.mark.asyncio
    async def test_embeddings_uses_embeddings_endpoint(self, client):
        """Regression: embedding models 400 on /api/generate — the client
        must POST /api/embeddings (prod: every embedding failed)."""
        mock_response = Mock()
        mock_response.json.return_value = {"embedding": [0.1] * 768}
        mock_response.raise_for_status = Mock()
        with patch.object(
            client._client, "post", return_value=mock_response
        ) as mock_post:
            result = await client.embeddings(model="nomic-embed-text", prompt="hi")
            assert result["embedding"] == [0.1] * 768
            assert mock_post.call_args.args[0].endswith("/api/embeddings")


class TestPromptTemplates:
    def test_base_prompt(self):
        prompt = get_base_prompt()
        assert "expert startup advisor" in prompt.lower()
        assert "json" in prompt.lower()

    def test_refine_prompt(self):
        template = get_refine_prompt()
        rendered = template.render(ORIGINAL_IDEA_CONTENT="Test business idea")
        assert "Test business idea" in rendered
        assert "elevator_pitch" in rendered
        # Guided discovery: one focused analytical question per turn, and
        # the coach must never end the session on its own.
        assert "ONE focused analytical question per turn" in rendered
        assert "Never end the session" in rendered
        # The user stop signal is what triggers the structured snapshot.
        assert "WHEN THE USER SIGNALS STOP" in rendered

    def test_refine_prompt_snapshot_limits(self):
        """REQ.124: the stop-signal snapshot fields carry the delivery caps."""
        template = get_refine_prompt()
        rendered = template.render(ORIGINAL_IDEA_CONTENT="Test business idea")
        assert "max 500 chars" in rendered
        assert "max 1000 chars" in rendered
        assert "max 600 chars" in rendered

    def test_value_proposition_canvas_prompt(self):
        template = get_prompt_template("VALUE_PROPOSITION_CANVAS")
        rendered = template.render(
            ORIGINAL_IDEA_CONTENT="Test business idea",
            SUPPORTING_MATERIAL="Extra context",
        )
        assert "Test business idea" in rendered
        assert "OUTPUT JSON SCHEMA" in rendered
        assert "strongest_fit" in rendered

    def test_competitors_prompt(self):
        template = get_competitors_prompt()
        rendered = template.render(ORIGINAL_IDEA_CONTENT="Test business idea")
        assert "Test business idea" in rendered
        assert "direct_competitors" in rendered

    def test_feasibility_prompt(self):
        template = get_feasibility_prompt()
        rendered = template.render(ORIGINAL_IDEA_CONTENT="Test business idea")
        assert "Test business idea" in rendered
        assert "technical_feasibility" in rendered

    def test_get_prompt_template(self):
        template = get_prompt_template("REFINE")
        assert isinstance(template, PromptTemplate)

        template = get_prompt_template("COMPETITORS")
        assert isinstance(template, PromptTemplate)

        template = get_prompt_template("FEASIBILITY_SCORE")
        assert isinstance(template, PromptTemplate)

    def test_invalid_prompt_template(self):
        with pytest.raises(ValueError):
            get_prompt_template("INVALID")


class TestMarkdownService:
    def test_render_markdown_safe_basic(self):
        md = "# Hello\n\nThis is **bold** and *italic* text."
        html = render_markdown_safe(md)
        assert "<h1>Hello</h1>" in html
        assert "<strong>bold</strong>" in html
        assert "<em>italic</em>" in html

    def test_render_markdown_safe_code(self):
        md = "Inline `code` and\n```python\nprint('hello')\n```"
        html = render_markdown_safe(md)
        assert "<code>code</code>" in html
        assert "<pre>" in html

    def test_render_markdown_safe_links(self):
        md = "[Link](https://example.com)"
        html = render_markdown_safe(md)
        assert 'href="https://example.com"' in html
        assert 'target="_blank"' in html
        assert 'rel="noopener noreferrer"' in html

    def test_render_markdown_safe_sanitizes(self):
        md = '<script>alert("xss")</script>'
        html = render_markdown_safe(md)
        assert "<script>" not in html

    def test_render_markdown_to_text(self):
        md = "# Title\n\nContent with **bold**."
        text = render_markdown_to_text(md, max_length=100)
        assert "Title" in text
        assert "Content with bold" in text

    def test_render_markdown_truncates(self):
        md = "A" * 200
        text = render_markdown_to_text(md, max_length=50)
        assert len(text) <= 53


class TestOllamaSchemas:
    def test_refine_output_valid(self):
        data = {
            "elevator_pitch": "A test elevator pitch that is long enough",
            "target_audience": "Developers",
            "core_value_proposition": "A core value proposition that is long enough",
            "monetization_strategy": "SaaS model",
        }
        output = RefineOutput(**data)
        assert output.elevator_pitch == "A test elevator pitch that is long enough"

    def test_refine_output_invalid(self):
        with pytest.raises(Exception):
            RefineOutput(
                elevator_pitch="Short",
                target_audience="Devs",
                core_value_proposition="Speed",
                monetization_strategy="SaaS",
            )

    def test_refine_output_snapshot_limits(self):
        """REQ.124: snapshot fields accept the guided-delivery caps and
        reject values beyond them."""
        output = RefineOutput(
            elevator_pitch="A" * 500,
            target_audience="B" * 500,
            core_value_proposition="C" * 1000,
            monetization_strategy="D" * 600,
        )
        assert len(output.elevator_pitch) == 500
        assert len(output.target_audience) == 500
        assert len(output.core_value_proposition) == 1000
        assert len(output.monetization_strategy) == 600
        with pytest.raises(Exception):
            RefineOutput(
                elevator_pitch="A" * 501,
                target_audience="B" * 501,
                core_value_proposition="C" * 1001,
                monetization_strategy="D" * 601,
            )

    def test_value_proposition_canvas_output_valid(self):
        data = {
            "customer_profile": "Solo founders building for niche audiences",
            "jobs_pains_gains": "Creators who lack a distribution channel today",
            "value_map": "Products that reduce friction create gains",
            "strongest_fit": "Strongest fit between audience and proposition",
            "mismatches": ["Unclear pricing"],
        }
        output = ValuePropositionCanvasOutput(**data)
        assert output.strongest_fit == "Strongest fit between audience and proposition"
        assert output.mismatches == ["Unclear pricing"]

    def test_value_proposition_canvas_output_invalid(self):
        with pytest.raises(Exception):
            ValuePropositionCanvasOutput(
                customer_profile="Short",
                jobs_pains_gains="J",
                value_map="V",
                strongest_fit="S",
            )

    def test_swot_prompt(self):
        template = get_prompt_template("SWOT")
        rendered = template.render(
            ORIGINAL_IDEA_CONTENT="Test business idea",
            SUPPORTING_MATERIAL="Extra context",
        )
        assert "Test business idea" in rendered
        assert "OUTPUT JSON SCHEMA" in rendered
        assert "strategic_insights" in rendered

    def test_swot_output_valid(self):
        output = SwotOutput(
            strengths=["Strong team"],
            weaknesses=["No channel"],
            opportunities=["New market"],
            threats=["Big competitor"],
            strategic_insights=["Focus on niche"],
        )
        assert output.strategic_insights == ["Focus on niche"]
        assert output.threats == ["Big competitor"]

    def test_swot_output_defaults(self):
        output = SwotOutput()
        assert output.strategic_insights == []

    def test_unit_economics_prompt(self):
        template = get_prompt_template("UNIT_ECONOMICS")
        rendered = template.render(
            ORIGINAL_IDEA_CONTENT="Test business idea",
            SUPPORTING_MATERIAL="Extra context",
        )
        assert "Test business idea" in rendered
        assert "OUTPUT JSON SCHEMA" in rendered
        assert "ltv_cac_ratio" in rendered

    def test_unit_economics_output_valid(self):
        data = {
            "cac": "Customer acquisition cost is ten thousand dollars",
            "arpu_aov": "Average revenue per user is twenty five dollars",
            "gross_margin": "Gross margin is sixty percent",
            "ltv": "Lifetime value is five hundred dollars",
            "ltv_cac_ratio": "LTV to CAC ratio is three point three",
            "cac_payback": "CAC payback period is eight months",
            "burn_break_even": "Burn multiple is two point five",
            "sensitivity": "Sensitivity varies by cohort",
        }
        output = UnitEconomicsOutput(**data)
        assert output.ltv == "Lifetime value is five hundred dollars"
        assert output.sensitivity == "Sensitivity varies by cohort"

    def test_unit_economics_output_invalid(self):
        with pytest.raises(Exception):
            UnitEconomicsOutput(cac="Short")

    def test_regulatory_prompt(self):
        template = get_prompt_template("REGULATORY")
        rendered = template.render(
            ORIGINAL_IDEA_CONTENT="Test business idea",
            SUPPORTING_MATERIAL="Extra context",
        )
        assert "Test business idea" in rendered
        assert "OUTPUT JSON SCHEMA" in rendered
        assert "counsel_questions" in rendered

    def test_regulatory_output_valid(self):
        output = RegulatoryOutput(
            compliance_areas=["Data privacy"],
            ip_notes=["Patent landscape unclear"],
            counsel_questions=["Is the use case patentable"],
        )
        assert output.counsel_questions == ["Is the use case patentable"]

    def test_risk_register_prompt(self):
        template = get_prompt_template("RISK_REGISTER")
        rendered = template.render(
            ORIGINAL_IDEA_CONTENT="Test business idea",
            SUPPORTING_MATERIAL="Extra context",
        )
        assert "Test business idea" in rendered
        assert "OUTPUT JSON SCHEMA" in rendered
        assert "early_warning" in rendered

    def test_risk_register_output_valid(self):
        output = RiskRegisterOutput(
            risks=[
                {
                    "likelihood": "Medium",
                    "impact": "High",
                    "early_warning": "Churn signals appear",
                    "mitigation": "Pilot cohort",
                    "contingency": "Fallback positioning",
                    "owner": "Founder",
                }
            ]
        )
        assert output.risks[0].likelihood == "Medium"
        assert output.risks[0].mitigation == "Pilot cohort"

    def test_competitors_output_valid(self):
        data = {
            "direct_competitors": [
                {
                    "name": "Competitor A",
                    "description": "A description",
                    "advantage_over_idea": "An advantage",
                }
            ],
            "indirect_competitors": ["Excel"],
            "differentiator": "Unique feature",
            "barriers_to_entry": ["High cost"],
        }
        output = CompetitorsOutput(**data)
        assert len(output.direct_competitors) == 1

    def test_feasibility_output_valid(self):
        data = {
            "overall_score": 7.5,
            "scores": {
                "technical_feasibility": {
                    "score": 8,
                    "reasoning": "Easy to build with standard tools",
                },
                "market_demand": {"score": 7, "reasoning": "Good demand in the market"},
                "capital_efficiency": {
                    "score": 8,
                    "reasoning": "Low capital requirement",
                },
            },
            "verdict": "RECOMMENDED",
        }
        output = FeasibilityOutput(**data)
        assert output.overall_score == 7.5
        assert output.verdict == Verdict.RECOMMENDED

    def test_validate_ollama_output(self):
        json_str = '{"elevator_pitch": "A test elevator pitch long enough", "target_audience": "Developers", "core_value_proposition": "A core value prop long enough", "monetization_strategy": "SaaS model"}'
        result = validate_ollama_output("REFINE", json_str)
        assert isinstance(result, RefineOutput)

    def test_validate_five_forces_output(self):
        from app.schemas.ollama_schemas import FiveForcesOutput

        json_str = '{"competitive_rivalry": "Several entrenched players compete on price and features in a growing market.", "threat_of_substitutes": "Spreadsheets and manual processes remain common workarounds.", "threat_of_new_entrants": "Moderate capital needs but strong brand loyalty protects incumbents.", "bargaining_power_of_buyers": "Fragmented buyers with low switching costs are price sensitive.", "bargaining_power_of_suppliers": "Commodity inputs from many vendors keep supplier power low.", "market_attractiveness": "Attractive niche with clear differentiation openings.", "primary_risks": ["Price war", "Platform dependency"], "recommendations": ["Own a narrow vertical first", "Build switching costs via integrations"]}'
        result = validate_ollama_output("FIVE_FORCES", json_str)
        assert isinstance(result, FiveForcesOutput)
        assert len(result.primary_risks) == 2

    def test_validate_five_forces_missing_field(self):
        import pytest as _pytest

        with _pytest.raises(Exception):
            validate_ollama_output("FIVE_FORCES", '{"competitive_rivalry": "x"}')

    def test_validate_pestel_output(self):
        from app.schemas.ollama_schemas import PestelOutput

        json_str = '{"political": "Stable policy environment with supportive startup legislation in place.", "economic": "Moderate inflation with steady consumer spending power overall.", "social": "Growing sustainability culture among younger demographics today.", "technological": "Rapid AI tooling advances lower build costs significantly.", "environmental": "Tightening packaging rules raise compliance costs somewhat.", "legal": "Standard consumer protection plus GDPR-style privacy duties.", "opportunities": ["Green subsidies"], "threats": ["Recession"], "recommendations": ["Launch in subsidised regions"]}'
        result = validate_ollama_output("PESTEL", json_str)
        assert isinstance(result, PestelOutput)
        assert result.opportunities == ["Green subsidies"]

    def test_validate_competitors_output(self):
        from app.schemas.ollama_schemas import CompetitorsOutput

        json_str = '{"direct_competitors": [{"name": "Acme", "description": "Market leader", "advantage_over_idea": "Brand recognition"}], "indirect_competitors": ["Spreadsheets"], "differentiator": "Local focus", "barriers_to_entry": ["Network effects"]}'
        result = validate_ollama_output("COMPETITORS", json_str)
        assert isinstance(result, CompetitorsOutput)
        assert result.direct_competitors[0].name == "Acme"

    def test_validate_competitors_partial_output(self):
        """Small models omit fields — partial output must validate with
        defaults rather than fail the run (UI regression)."""
        from app.schemas.ollama_schemas import CompetitorsOutput

        result = validate_ollama_output(
            "COMPETITORS",
            '{"direct_competitors": [{"name": "Acme"}], "differentiator": "Local focus"}',
        )
        assert isinstance(result, CompetitorsOutput)
        assert result.direct_competitors[0].description == ""
        assert result.indirect_competitors == []
        assert result.barriers_to_entry == []

    def test_validate_competitors_empty_output(self):
        from app.schemas.ollama_schemas import CompetitorsOutput

        result = validate_ollama_output("COMPETITORS", "{}")
        assert isinstance(result, CompetitorsOutput)
        assert result.direct_competitors == []

    def test_validate_coerces_list_shaped_pestel(self):
        """Recorded prod failure: PESTEL `political` arrived as a list of
        junk objects. Usable strings are joined; the run survives."""
        from app.schemas.ollama_schemas import PestelOutput

        long_text = "Stable policy environment with supportive startup rules."
        json_str = (
            '{"political": [{"_id": "governance_stub"}, "Stable policy environment with supportive startup rules."], '
            '"economic": "Moderate inflation with steady consumer spending power overall.", '
            '"social": "Growing sustainability culture among younger demographics today.", '
            '"technological": "Rapid AI tooling advances lower build costs significantly.", '
            '"environmental": "Tightening packaging rules raise compliance costs somewhat.", '
            '"legal": "Standard consumer protection plus GDPR-style privacy duties.", '
            '"opportunities": ["Green subsidies"], "threats": ["Recession"], '
            '"recommendations": ["Launch in subsidised regions"]}'
        )
        result = validate_ollama_output("PESTEL", json_str)
        assert isinstance(result, PestelOutput)
        assert long_text in result.political

    def test_validate_coerces_list_shaped_refine(self):
        """Recorded prod failure: Refine `elevator_pitch` arrived as a list."""
        from app.schemas.ollama_schemas import RefineOutput

        json_str = (
            '{"elevator_pitch": ["A focused elevator pitch long enough here"], '
            '"target_audience": "Developers", '
            '"core_value_proposition": "A core value prop long enough", '
            '"monetization_strategy": "SaaS model"}'
        )
        result = validate_ollama_output("REFINE", json_str)
        assert isinstance(result, RefineOutput)
        assert result.elevator_pitch == "A focused elevator pitch long enough here"

    def test_validate_coerces_dict_shaped_market_sizing(self):
        """Recorded prod failure: MarketSizing `tam` arrived as a dict."""
        json_str = (
            '{"tam": {"$1.4B Total Addressable Market": "500M users times average revenue per user account"}, '
            '"sam": "Serviceable market slice defined by geography and segment targeting.", '
            '"som": "Obtainable share within three years given sales capacity constraints.", '
            '"summary_table": "TAM 1.4B, SAM 300M, SOM 40M with stated formulas.", '
            '"key_assumptions": ["Pricing holds"]}'
        )
        from app.schemas.ollama_schemas import MarketSizingOutput

        result = validate_ollama_output("MARKET_SIZING", json_str)
        assert isinstance(result, MarketSizingOutput)
        assert "1.4B" in result.tam

    def test_validate_truncated_json_still_fails_honestly(self):
        """Recorded prod failure: truncated FIVE_FORCES JSON must still raise
        (so the retry path engages) rather than validate garbage."""
        import pytest as _pytest

        with _pytest.raises(Exception):
            validate_ollama_output(
                "FIVE_FORCES", '{"competitive_rivalry": "Several entrenched'
            )

    def test_validate_unknown_action_lists_known(self):
        import pytest as _pytest

        with _pytest.raises(ValueError, match="NO_SUCH_ACTION"):
            validate_ollama_output("NO_SUCH_ACTION", "{}")
        try:
            validate_ollama_output("NO_SUCH_ACTION", "{}")
        except ValueError as e:
            assert "REFINE" in str(e) and "VRIO" in str(e)

    def test_validate_ollama_output_invalid(self):
        with pytest.raises(Exception):
            validate_ollama_output("REFINE", "invalid json")

    def test_validate_prd_output(self):
        from app.schemas.ollama_schemas import PrdOutput

        json_str = '{"executive_summary": "Problem X for audience Y with KPI Z clearly stated here.", "user_personas": "Primary persona works this way and feels that pain daily.", "product_scope": "MVP must-haves listed, nice-to-haves deferred to phase two.", "functional_requirements": "Given a user When they act Then the system responds accordingly.", "non_functional_requirements": "99.9% uptime, encrypted data, GDPR compliant posture.", "ux_guidelines": "Three-step flow with loading, empty and error states covered.", "assumptions_risks": "Depends on API Q with fallback and mitigation plan.", "open_questions": ["What is the pricing model?", "Which platform first?"]}'
        result = validate_ollama_output("PRD_DOC", json_str)
        assert isinstance(result, PrdOutput)
        assert len(result.open_questions) == 2

    def test_validate_prd_too_many_questions(self):
        import pytest as _pytest

        qs = ", ".join(f'"q{i}"' for i in range(6))
        json_str = (
            '{"executive_summary": "'
            + "x" * 30
            + '", "user_personas": "'
            + "x" * 30
            + '", "product_scope": "'
            + "x" * 30
            + '", "functional_requirements": "'
            + "x" * 30
            + '", "non_functional_requirements": "'
            + "x" * 30
            + '", "ux_guidelines": "'
            + "x" * 30
            + '", "assumptions_risks": "'
            + "x" * 30
            + '", "open_questions": ['
            + qs
            + "]}"
        )
        with _pytest.raises(Exception):
            validate_ollama_output("PRD_DOC", json_str)

    def test_embedding_text_uses_excerpt_not_raw_json(self):
        """Similarity quality: embedded text must be the human-readable
        pitch, not the raw JSON blob (shared schema keys inflate scores
        between unrelated same-prompt ideas)."""
        import json as _json

        from app.models import Idea
        from app.services.embedding_service import embedding_text

        idea = Idea(
            prompt_title="Weekend Activities",
            raw_content=_json.dumps(
                {
                    "elevator_pitch": "Guided night walks through Pakuranga forest",
                    "target_audience": "Local families",
                    "core_value_proposition": "Safe outdoor fun",
                    "monetization_strategy": "Ticket sales",
                }
            ),
        )
        text = embedding_text(idea)
        assert "Guided night walks through Pakuranga forest" in text
        assert "Weekend Activities" in text
        assert '"elevator_pitch"' not in text
        assert '"target_audience"' not in text


class TestDiscovery:
    def _skill(self, base, dirname, name, desc):
        d = base / dirname
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\nBody here.\n"
        )
        return d

    def test_list_skills_parses_frontmatter(self, tmp_path, monkeypatch):
        from app.services.discovery import list_skills

        self._skill(tmp_path / "skills", "ux", "ux-pro", "Design help.")
        monkeypatch.setenv("SKILLS_DIRS", str(tmp_path / "skills"))
        assert list_skills() == [
            {
                "name": "ux-pro",
                "description": "Design help.",
                "source": str(tmp_path / "skills"),
            }
        ]

    def test_list_skills_missing_dir_is_empty(self, tmp_path, monkeypatch):
        from app.services.discovery import list_skills

        monkeypatch.setenv("SKILLS_DIRS", str(tmp_path / "nope"))
        assert list_skills() == []

    def test_skill_dirs_default_to_container_mounts(self, monkeypatch):
        from pathlib import Path

        from app.services import discovery as disc

        monkeypatch.delenv("SKILLS_DIRS", raising=False)
        assert disc.skill_dirs() == [
            Path("/opencode-skills/opencode"),
            Path("/opencode-skills/agents"),
        ]

    def test_skill_dirs_env_overrides_default(self, tmp_path, monkeypatch):
        from pathlib import Path

        from app.services import discovery as disc

        monkeypatch.setenv("SKILLS_DIRS", str(tmp_path / "custom"))
        assert disc.skill_dirs() == [Path(str(tmp_path / "custom"))]

    def test_read_skill_body(self, tmp_path, monkeypatch):
        from app.services.discovery import read_skill_body

        self._skill(tmp_path / "skills", "ux", "ux-pro", "Design help.")
        monkeypatch.setenv("SKILLS_DIRS", str(tmp_path / "skills"))
        assert "# ux-pro" in read_skill_body("ux-pro")
        assert read_skill_body("missing") is None

    def test_list_and_read_guidelines(self, tmp_path, monkeypatch):
        from app.services import discovery as disc

        (tmp_path / "tone.md").write_text("# Tone\nBe crisp.\n")
        monkeypatch.setenv("GUIDELINES_DIR", str(tmp_path))
        assert disc.list_guidelines() == [
            {
                "name": "tone",
                "file": "tone.md",
                "size": (tmp_path / "tone.md").stat().st_size,
            }
        ]
        assert "Be crisp" in disc.read_guideline("tone")

    def test_read_guideline_rejects_traversal(self, tmp_path, monkeypatch):
        from app.services import discovery as disc

        monkeypatch.setenv("GUIDELINES_DIR", str(tmp_path))
        assert disc.read_guideline("../secret") is None
        assert disc.read_guideline(".hidden") is None
        assert disc.read_guideline("missing") is None

    def test_validate_design_doc_output(self):
        json_str = (
            '{"architecture": "Single service with Postgres and Redis backing it up.", '
            '"screens": "Dashboard list plus detail modal with tabbed sections.", '
            '"data_model": "Ideas table with status enum plus comment threads.", '
            '"api_contracts": "GET list with filters plus PATCH status endpoint.", '
            '"build_notes": "Build list first, then modal, then background jobs.", '
            '"open_questions": ["Which auth provider?"]}'
        )
        from app.schemas.ollama_schemas import DesignDocOutput

        result = validate_ollama_output("DESIGN_DOC", json_str)
        assert isinstance(result, DesignDocOutput)
        assert result.open_questions == ["Which auth provider?"]


class TestTokenLifetime:
    def test_access_token_honours_config_expiry(self, app):
        """Regression: create_tokens hardcoded 15min, ignoring
        JWT_ACCESS_TOKEN_EXPIRES (users logged out every 15min)."""
        import jwt as pyjwt

        with app.app_context():
            from app.extensions import db
            from app.models import User
            from app.utils.auth import create_tokens

            user = User(email="tokenlife@test.com")
            user.set_password("password123")
            db.session.add(user)
            db.session.commit()

            tokens = create_tokens(str(user.id), "USER", user.email)
            payload = pyjwt.decode(
                tokens["access_token"], options={"verify_signature": False}
            )
            expected = app.config["JWT_ACCESS_TOKEN_EXPIRES"].total_seconds()
            assert payload["exp"] - payload["iat"] == expected


class TestBeatHeartbeat:
    def test_write_then_check_fresh(self):
        from app.tasks.maintenance_tasks import (
            HEARTBEAT_KEY,
            check_beat_heartbeat,
            write_beat_heartbeat,
        )

        class FakeRedis:
            def __init__(self):
                self.d = {}

            def set(self, k, v):
                self.d[k] = v

            def get(self, k):
                return self.d.get(k)

        r = FakeRedis()
        write_beat_heartbeat(r)
        assert HEARTBEAT_KEY in r.d
        assert check_beat_heartbeat(r) is True

    def test_missing_key_grace_passes(self):
        from app.tasks.maintenance_tasks import check_beat_heartbeat

        class FakeRedis:
            def get(self, k):
                return None

        assert check_beat_heartbeat(FakeRedis()) is True

    def test_stale_heartbeat_fails(self):
        from datetime import datetime, timedelta, timezone

        from app.tasks.maintenance_tasks import check_beat_heartbeat

        class FakeRedis:
            def get(self, k):
                return (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()

        assert check_beat_heartbeat(FakeRedis()) is False

    def test_broken_redis_fails(self):
        from app.tasks.maintenance_tasks import check_beat_heartbeat

        class FakeRedis:
            def get(self, k):
                raise ConnectionError("down")

        assert check_beat_heartbeat(FakeRedis()) is False


class TestSlackService:
    def test_no_token_returns_none(self, monkeypatch):
        from app.services import slack_service

        monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
        assert slack_service.post_idea("#general", {"reference_code": "IDEA-1"}) is None

    def test_success_returns_ts(self):
        from unittest.mock import MagicMock

        from app.services import slack_service

        client = MagicMock()
        client.chat_postMessage.return_value = {"ts": "123.456", "ok": True}
        ts = slack_service.post_idea(
            "#general",
            {"reference_code": "IDEA-1", "status": "SPARK"},
            "http://x",
            client=client,
        )
        assert ts == "123.456"
        kwargs = client.chat_postMessage.call_args.kwargs
        assert kwargs["channel"] == "#general"
        assert isinstance(kwargs["blocks"], list)

    def test_failure_returns_none(self):
        from unittest.mock import MagicMock

        from app.services import slack_service

        client = MagicMock()
        client.chat_postMessage.side_effect = RuntimeError("boom")
        assert (
            slack_service.post_idea(
                "#general", {"reference_code": "IDEA-1"}, "http://x", client=client
            )
            is None
        )

    def test_rate_limit_retries_once(self):
        from unittest.mock import MagicMock

        from app.services import slack_service

        class RateLimited(Exception):
            def __init__(self):
                self.response = {"headers": {"Retry-After": "0"}}

        client = MagicMock()
        client.chat_postMessage.side_effect = [RateLimited(), {"ts": "1.0", "ok": True}]
        ts = slack_service.post_idea(
            "#general", {"reference_code": "IDEA-1"}, "http://x", client=client
        )
        assert ts == "1.0"
        assert client.chat_postMessage.call_count == 2


class TestSlackReactions:
    def _seed_idea(self, db, ref="IDEA-SV"):
        from app.models import Idea, PromptConfig, User, UserRole

        admin = User(email="admin_slack@test.com", role=UserRole.ADMIN)
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()
        prompt = PromptConfig(
            title="Slack Votes",
            prompt_body="Test",
            interval_minutes=60,
            model_name="llama3:8b",
            created_by_id=admin.id,
        )
        db.session.add(prompt)
        db.session.commit()
        idea = Idea(
            reference_code=ref,
            prompt_title="T",
            raw_content="c",
            prompt_config_id=prompt.id,
        )
        db.session.add(idea)
        db.session.commit()
        return idea

    def _mock_client(self, email="voter@test.com"):
        from unittest.mock import MagicMock

        client = MagicMock()
        client.users_info.return_value = {
            "user": {"profile": {"email": email}, "real_name": "Voter"}
        }
        return client

    def test_provision_new_user_by_email(self, celery_app):
        with celery_app.app_context():
            from app.extensions import db
            from app.models import User, UserRole
            from app.services import slack_service

            user = slack_service.get_or_provision_user(self._mock_client(), "U123")
            assert user.email == "voter@test.com"
            assert user.role == UserRole.USER
            assert user.slack_user_id == "U123"
            # Second call resolves by slack id, no duplicate.
            same = slack_service.get_or_provision_user(self._mock_client(), "U123")
            assert same.id == user.id
            assert User.query.filter_by(email="voter@test.com").count() == 1

    def test_link_existing_email_account(self, celery_app):
        with celery_app.app_context():
            from app.extensions import db
            from app.models import User, UserRole
            from app.services import slack_service

            admin = User(email="linked@test.com", role=UserRole.USER)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()
            user = slack_service.get_or_provision_user(
                self._mock_client("linked@test.com"), "U999"
            )
            assert user.id == admin.id
            assert user.slack_user_id == "U999"
            assert user.role == UserRole.USER

    def test_vote_add_flip_rescind(self, celery_app):
        with celery_app.app_context():
            from app.extensions import db
            from app.models import User, UserRole
            from app.services import slack_service

            idea = self._seed_idea(db)
            user = User(email="flip@test.com", role=UserRole.USER)
            user.set_password("admin123")
            db.session.add(user)
            db.session.commit()
            assert slack_service.apply_slack_vote(user, idea.id, 1, True) == 1
            assert slack_service.apply_slack_vote(user, idea.id, -1, True) == -1
            assert slack_service.apply_slack_vote(user, idea.id, -1, False) == 0
            # Removing a vote you don't hold changes nothing.
            assert slack_service.apply_slack_vote(user, idea.id, -1, False) == 0

    def test_event_dedup(self, celery_app):
        with celery_app.app_context():
            from app.services import slack_service

            assert slack_service.mark_event_seen("Ev001") is True
            assert slack_service.mark_event_seen("Ev001") is False

    def test_handle_reaction_end_to_end(self, celery_app):
        with celery_app.app_context():
            from app.extensions import db
            from app.models import SlackPost
            from app.services import slack_service

            idea = self._seed_idea(db, ref="IDEA-SE")
            db.session.add(
                SlackPost(idea_id=idea.id, channel_id="C1", message_ts="111.222")
            )
            db.session.commit()
            client = self._mock_client("react@test.com")
            out = slack_service.handle_reaction_event(
                client,
                {
                    "reaction": "+1",
                    "user": "U555",
                    "item": {"type": "message", "channel": "C1", "ts": "111.222"},
                },
                event_id="Ev100",
                event_type="reaction_added",
            )
            assert out == "vote:net=1"
            # Redelivery is a no-op.
            assert (
                slack_service.handle_reaction_event(
                    client,
                    {
                        "reaction": "+1",
                        "user": "U555",
                        "item": {"type": "message", "channel": "C1", "ts": "111.222"},
                    },
                    event_id="Ev100",
                    event_type="reaction_added",
                )
                == "duplicate"
            )
            # Unknown emoji ignored.
            assert (
                slack_service.handle_reaction_event(
                    client,
                    {
                        "reaction": "eyes",
                        "user": "U555",
                        "item": {"type": "message", "channel": "C1", "ts": "111.222"},
                    },
                    event_id="Ev101",
                    event_type="reaction_added",
                )
                == "ignored-reaction"
            )
            # Unknown message ignored.
            assert (
                slack_service.handle_reaction_event(
                    client,
                    {
                        "reaction": "+1",
                        "user": "U555",
                        "item": {"type": "message", "channel": "C9", "ts": "999.999"},
                    },
                    event_id="Ev102",
                    event_type="reaction_added",
                )
                == "unknown-message"
            )
