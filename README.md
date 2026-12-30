# AutoReport (POC)

[![tests](https://github.com/7-lim/AutoReport/actions/workflows/tests.yml/badge.svg)](https://github.com/7-lim/AutoReport/actions/workflows/tests.yml)

A **multi-agent system** that turns a **business need written in natural language** into a
**Power BI report** ready to open in Power BI Desktop (PBIR format). AI agents analyze
the need, build the report through tools, check it and fix it themselves, using the
**Power BI semantic model** as the source of truth. The Power BI team stays in control:
it reviews the report and publishes it.

More detail (in French): scope in [docs/cadrage.md](docs/cadrage.md), flow, folders and
files in [docs/architecture.md](docs/architecture.md), evaluation figures in
[docs/evaluation.md](docs/evaluation.md), demo walkthrough in
[docs/demo_script.md](docs/demo_script.md).

> The code base, CLI options and traces are in French: identifiers such as
> `concepteur` (Designer), `critique` (Critic) or `--modele-semantique` are kept as is.
> The report itself follows the language of the need (see [Language](#language)).

## How it works

Specialized agents share the work. The LLM only picks tools and fills fields; the PBIR
JSON is always written by Python code, and only fields that exist in the Power BI model
(read directly, or described by a data dictionary) are accepted.

```mermaid
flowchart LR
    B["Business need<br/>(natural language)"] --> A["Analyst<br/>measures, axes, assumptions"]
    A --> C["Designer<br/>builds the spec with tools"]
    C --> K["Critic<br/>deterministic checks<br/>then one LLM review"]
    K -->|"fixes (3 loops max)"| C
    K -->|ok| G["Python generator<br/>+ skills"]
    G --> R["Name.Report/ (PBIR)<br/>+ Name.trace.md"]
    K -.->|"then, option --mesures"| M["Measure agent<br/>DAX to review"]
    M -.-> D[("Power BI Desktop<br/>MCP, read-only")]
```

One run, step by step (the orchestrator holds the shared state, the call budget
`AUTOREPORT_MAX_APPELS` and the stop conditions):

```mermaid
sequenceDiagram
    actor U as User
    participant O as Orchestrator
    participant A as Analyst
    participant C as Designer
    participant K as Critic
    participant L as LLM (Groq, Gemini fallback)
    participant G as Generator

    U->>O: need in natural language
    O->>A: analyze the need
    A->>L: 1 call, structured output
    L-->>A: measures, axes, ambiguities
    A-->>O: analysis + assumptions (or questions to the user)
    loop 3 loops max
        O->>C: build, or fix, the spec
        C->>L: tool calls
        L-->>C: ajouter_visuel, ajouter_filtre, terminer...
        C-->>O: report spec
        O->>K: review the spec
        K->>G: trial generation + PBIR schemas
        G-->>K: ok, or errors
        opt checks ok, review not done yet
            K->>L: LLM review (once)
            L-->>K: accepted remarks
        end
        K-->>O: ok, or concrete fixes
    end
    O->>G: generate the final report
    G-->>U: Name.Report/ + Name.trace.md
```

Real excerpt from the "Étapes de l'agent" (agent steps) section of a trace. Need: "Quelle
part de nos clients est en contrat mensuel, selon le mode de paiement ?" (what share of
our customers is on a monthly contract, by payment method), with `--mesures` and
validation on Power BI Desktop:

```text
2. analyste · analyser_besoin → mesures : nb_clients ; axes : mode_paiement, contrat ; 0 ambiguite(s)
3. concepteur · valeurs_dimension('contrat') → Mensuel, Un an, Deux ans
4. concepteur · ajouter_filtre → ok : filtre 1 = contrat egal Mensuel
5. concepteur · ajouter_visuel → ok : visuel 1 = bar_chart(nb_clients par mode_paiement)
6. concepteur · terminer → 1 visuel(s), 1 filtre(s)
7. critique · valider_spec + couverture + regles_conception → 1 correctif(s)
8. orchestrateur · renvoi au concepteur → 1 correctif(s)
9. concepteur · retirer_visuel → ok : visuel 1 retire (bar_chart(nb_clients par mode_paiement)) ; les suivants sont renumerotes
10. concepteur · ajouter_visuel → ok : visuel 1 = bar_chart(nb_clients par contrat / mode_paiement)
11. concepteur · terminer → 1 visuel(s), 1 filtre(s)
12. critique · valider_spec + couverture + regles_conception + generation + schemas_pbir → ok
14. mesures · proposer_mesures → 1 proposition(s) : part_clients_contrat_mensuel ; controles ok
15. mesures · valider_dax → 1 mesure(s) validee(s) sur le modele, 0 en erreur
```

And the proposed measure, to review before creating it in the model
(`Name.mesures_proposees.md`):

```dax
Part des clients en contrat mensuel =
DIVIDE(CALCULATE(COUNTROWS('Clients'), 'Clients'[contrat] = "Mensuel"), [Nombre de clients])
```

## Features

| Feature | Result |
| --- | --- |
| Analyst, Designer and Critic agents (`agents/`, default mode) | 10 Telco needs: 10/10 valid, relevance 0.93 / 1.00 / 1.00 (vs 0.78 / 0.90 / 0.60 with a single call) |
| Power BI model read directly (`--modele-semantique`) | 8 needs on 3 tables: 8/8, 0.92 / 1.00 / 1.00 |
| JSON data dictionary (`--dictionnaire`), as an alternative | 8 needs on 3 tables: 8/8, 1.00 / 1.00 / 1.00 |
| Reports in the language of the need (`nlu/langue.py`) | 5 Telco needs in English: 5/5, 0.87 / 1.00 / 1.00, same as in French |
| Editing an existing report (`--modifier`) | 6/6 requests applied, the rest untouched |
| Measure agent: DAX proposed for missing KPIs (`--mesures`) | 7/8, validated on Power BI Desktop (MCP, read-only) |
| 9 visual types, filters and multiple pages (`skills/`) | valid against the Microsoft PBIR schemas |
| Several LLM providers with fallback: Groq, then Gemini (`nlu/llm.py`) | budget of 10 calls per report |
| Local web interface (`python -m interface`) | generate, edit, evaluate without the command line |
| Tests and checks (`pytest`, `scripts/verifier.py`) | 660 tests without network, on every push (GitHub Actions) |

Relevance is the overlap (Jaccard index) between what the agents choose and a reference
answer written by hand, for KPIs / dimensions / visuals.

## Language

The need can be written in any language the LLM understands. AutoReport detects it
(`nlu/langue.py`, no LLM call) and the agents write every displayed text in that language:
report title, visual titles, the Analyst's questions and assumptions. Field and measure
names stay the ones of the model. A French need keeps exactly the same prompts as before,
so all recorded evaluations still replay. Edit mode keeps the language of the existing
report, and proposed DAX measures follow the language of the model's measures.

```bash
python -m generator "Churn rate by contract type, with the average monthly revenue." --sortie out/
```

## Installation

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows PowerShell
pip install -r requirements.txt
copy .env.example .env            # then paste GROQ_API_KEY (and GEMINI_API_KEY as fallback)
python scripts/franciser_dataset.py   # builds data/telco_churn_fr.csv
```

Keys (free tiers): Groq https://console.groq.com/keys, Gemini
https://aistudio.google.com/apikey. Main and fallback models: `AUTOREPORT_MODELE`,
`AUTOREPORT_MODELES_SECOURS` (see `.env.example`). When a model is out of quota,
overloaded or too slow (90 s), the next one takes over; the trace shows which provider
and model answered.

## Usage

### Web interface (no commands)

```bash
python -m interface        # opens http://localhost:8501 in the browser
```

| Page | What it does |
| --- | --- |
| Nouveau rapport (new report) | Pick a source (a `.SemanticModel` of the project, or a dictionary: Telco, TelecomChurn, built), type the need or click an example, generate. The Analyst's questions show up as buttons and the agent steps appear live; then the trace, the spec, the proposed measures and the `.Report` as a zip. |
| Modifier un rapport (edit) | Pick a report in `out/`, type the change; the previous version is kept as `.Report.bak`. |
| Évaluation | Replay the evaluations (no calls) and see the scores per need against the references. |
| Dictionnaire | Upload CSV files (and/or a `.SemanticModel` folder) to build a dictionary, usable right away. |

The page calls the same functions as the command line (same agents, same budget, same
checks). It only listens on `localhost` and never shows the keys, only whether they are set.
Reports go to `out/interface/`.

### Command line

```bash
# LLM call on a test need (GROQ_API_KEY or GEMINI_API_KEY required):
python -m nlu --fixture 1

# Real call on a free need:
python -m nlu "Taux de résiliation par type de contrat, avec le revenu mensuel moyen."

# Matching against the real column names of the open model:
python -m nlu --fixture 1 --champs-modele data/telco_churn_fr.csv
python -m nlu --fixture 1 --champs-modele "type_contrat,churn_rate,arpu_mensuel"
```

Output: readable trace (KPIs / dimensions / filters / visuals), JSON spec, optional
matching, validation report.

### Check everything in one command

```bash
python scripts/verifier.py                   # free stages: no LLM call (~4 min)
python scripts/verifier.py --live 2          # + 2 needs end to end, real calls (~10)
python scripts/verifier.py --desktop teleco  # + measure DAX validated on Power BI Desktop
```

From the cheapest check to the most expensive:

| Stage | What is checked | Cost |
| --- | --- | --- |
| 1 | `pytest` suite (LLM simulated) | 0 calls |
| 2 | Microsoft PBIR schemas on the test needs (`-m pbir_schema`) | 0 calls (schemas downloaded once) |
| 3 | Replay of every evaluation (pipeline, correction, agent, agent on TelecomChurn with the dictionary and with the model read directly, agent on English needs, edit, measures), each compared with its reference score: any drop is a failure | 0 calls |
| 4 | `--live N`: N needs in agent mode with real calls (spec, binding, schemas) | ~5 calls per need |
| 5 | `--desktop NAME`: replayed measures validated on the open model (`Validate` only) | 0 LLM calls |

Stages 4 and 5 only run if the free stages pass. Report in
`out/verification_<date>.md`, exit code 0 if everything passes.

### Generate a PBIR report

```bash
python -m generator --fixture 1 --sortie out/
python -m generator "Taux de résiliation par type de contrat" --sortie out/ --nom "Churn contrat"
python -m generator --fixture 1 --sortie out/ --mode pipeline   # a single extraction, one call
```

Agent mode (described below) is the default: 4 to 10 LLM calls per report, for better
relevance on the 10 test needs (0.93 / 1.00 / 1.00 vs 0.78 / 0.90 / 0.60 in pipeline
mode, `docs/evaluation.md`). `--mode pipeline` makes a single extraction (one call),
useful when the daily quota is almost used up.

Produces `out/<Name>.Report/` (PBIR report layer) + `out/<Name>.trace.md`. Put this folder
next to `<model>.SemanticModel/`, then open `out/<Name>.Report/definition.pbir` in
Power BI Desktop.

Self-correction loop of pipeline mode (off by default; `--corriger` selects the pipeline
when `--mode` is omitted): if the spec uses a key missing from the dictionary, or a
dimension missing from the model (`--champs-modele`), the LLM gets the rejected spec,
each problem and the closest valid keys, then fixes it (3 rounds max, extraction
included, within the `AUTOREPORT_MAX_APPELS` budget). The trace gets the "Boucle de
correction" and "Budget" sections.

```bash
python -m generator --fixture 1 --sortie out/ --corriger --champs-modele data/telco_churn_fr.csv
python -m nlu --fixture 1 --corriger --max-tours 2
```

Agent mode (the default; the pipeline stays available with `--mode pipeline`): a
Designer agent builds the spec with tools (compact dictionary index,
`rechercher_dictionnaire`, `charger_skill`, `ajouter_visuel`, `ajouter_filtre`…), then a
Critic runs the deterministic checks (`valider_spec`, design rules, binding, trial
generation, PBIR schemas) and sends concrete fixes back, 3 loops max, within the
`AUTOREPORT_MAX_APPELS` budget. The LLM never writes PBIR JSON. The trace gets the
"Étapes de l'agent", "Boucles de correction" and "Budget" sections.

```bash
python -m generator --fixture 1 --sortie out/ --sans-questions
python -m generator "Taux de resiliation par type de contrat" --sortie out/ --sans-schemas-pbir
```

### Read the Power BI model directly (no dictionary)

```bash
python -m generator "Taux de résiliation par opérateur" --sortie out/ \
    --modele-semantique demo-autoReport2/TelecomChurn.SemanticModel
# optional: the source CSV files, profiled locally, for types and values
python -m generator "..." --sortie out/ --modele-semantique <Name>.SemanticModel \
    --csv clients=data/telecom_clients.csv --csv operateurs=data/telecom_operateurs.csv
```

The `<Name>.SemanticModel` folder (TMDL) becomes the source of truth, with no JSON file to
maintain: tables, columns and types, measures (real name, DAX, format), relationships,
and what the team wrote in the model: descriptions (`///`) and Q&A synonyms. No LLM
call and no data read: only the model structure. Hidden objects and automatic date tables
are skipped; the model name and the binding fields come from the model. Column values
(e.g. "Mensuel" for a filter) are not in the model: `--csv` adds them. For better results
on vague needs, describe measures and columns and add synonyms in Power BI. The JSON
dictionary (`--dictionnaire`) is still available. The web interface offers the project's
`.SemanticModel` folders as sources.

### Edit a generated report

`--modifier` reads a `<Name>.Report/` folder back into a spec (`generator/lecture.py`),
lets the agents apply the request (Designer + Critic, without the Analyst or the LLM
review: 2 to 4 calls), then regenerates the report in the same folder. The previous
version is copied to `<Name>.Report.bak/` and the trace starts with a "Modifications"
section (visuals changed, added or removed, filters). The Critic only reports new
problems: the rest of the report is left alone.

```bash
python -m generator --modifier out/churn_contrat.Report "transforme le bar chart en line chart"
python -m generator --modifier out/churn_contrat.Report "limite le rapport aux clients seniors" --champs-modele data/telco_churn_fr.csv
```

Anything the reader does not understand (an unsupported visual type, a field missing
from the dictionary, a manual filter from the old trace) stops the command, because
regenerating would lose it; `--forcer` goes on without those items and lists them in the
trace. Visual positions are recomputed by `mise_en_page`.

### Propose missing measures

When the need asks for a KPI the model does not have ("part des contrats mensuels",
"taux d'adoption de la fibre"), `--mesures` has the measure agent write its DAX, after
the report. Proposals go to `<Name>.mesures_proposees.md`, for the Power BI team to
review: they are never used by the report nor created in the model. Each proposal first
goes through free checks (dictionary columns and measures, stored values, `DIVIDE` for a
rate, no analysis axis disguised as a measure, no duplicate of an existing measure); an
error triggers a fix. Separate budget: `AUTOREPORT_MAX_APPELS_MESURES` (3 by default,
usually 1 call).

With a multi-table model, the agent sees each table's columns and the relationships,
qualifies each column with its own table (`'usage'[data_used]`) and says which table the
measure belongs to; the checks reject a column cited with the wrong table and give the
right one. A single-table model keeps exactly the same prompt.

```bash
python -m generator "Part des contrats mensuels selon le mode de paiement" --sortie out/ --mesures
python -m generator --fixture 1 --sortie out/ --mesures --modele-desktop telco
```

`--modele-desktop <name of the open file>` (or `auto`) also validates the DAX on the model
open in Power BI Desktop, through Microsoft's Power BI Modeling MCP server
(`@microsoft/powerbi-modeling-mcp`, Node.js required, Windows):

- the server always runs with `--readonly`; Python calls only three operations (list the
  local instances, connect, validate a query) and the LLM never sees its tools;
- the `Validate` operation parses the query without running it: no data comes back, only
  the error message is sent to the LLM for a fix;
- the server licence (https://go.microsoft.com/fwlink/?LinkId=2381247) must be read and
  accepted **by you** (`PBI_MODELING_MCP_ACCEPT_EULA=true` in `.env`); AutoReport never
  accepts it for you. Without it, without Node.js or without Desktop open, proposals are
  simply marked "non validée sur le modèle" (not validated on the model).

For another model, give its `.SemanticModel` folder (see above), or its dictionary and
PBIP name:

```powershell
python -m generator `
  "Analysez le taux de resiliation et la consommation moyenne de donnees par operateur telecom." `
  --dictionnaire "out/telecom_churn_dictionary.draft.json" `
  --sortie "demo-autoReport2" `
  --nom "Analyse churn telecom" `
  --modele TelecomChurn
```

The need must match concepts that exist in the model used. The 10 test needs
(`--fixture N`) target the Telco model, not TelecomChurn.

### Build a dictionary from a model or CSV files

The builder reads a TMDL semantic model, optional profiling CSV files, or a set of CSV
files without a model. It produces a JSON draft and a quality report:

```bash
python -m dictionary_builder --modele demo-autoReport/Teleco.SemanticModel `
  --sortie out/ --nom telco

python -m dictionary_builder `
  --modele demo-autoReport2/TelecomChurn.SemanticModel `
  --csv clients=data/telecom_clients.csv `
  --csv usage=data/telecom_usage.csv `
  --csv operateurs=data/telecom_operateurs.csv `
  --sortie out/ --nom telecom_churn --langue-donnees en

python -m dictionary_builder --csv clients=data/clients.csv `
  --sortie out/ --nom clients --langue-donnees en
```

The `*_dictionary.draft.json` and `*_dictionary.rapport.md` files are meant for human
review before use.

### Score a generated dictionary

The scorer compares a generated dictionary with a reference one (by default
`data_dictionary/telco_dictionary.json`) and measures the coverage of dimensions,
measures and tables:

```bash
python scripts/score_dictionnaire.py --draft out/telco_dictionary.draft.json
python scripts/score_dictionnaire.py --draft out/telco_dictionary.draft.json --reference data_dictionary/telco_dictionary.json --json
```

It returns an overall score between 0 and 1 and lists missing or extra concepts.

Check compliance with the Microsoft schemas (optional, network + `jsonschema`):

```bash
python scripts/valider_pbir.py out/<Name>.Report
```

## Tests

```bash
pytest                 # test suite (LLM simulated, no network call)
pytest -m live tests/test_llm_live.py   # 1 real call per provider + 1 Groq extraction
pytest -m live         # + relevance score on 10 real calls (keys required)
python scripts/evaluer_agent.py --mode pipeline   # evaluation on the 10 needs, replayed without network
python scripts/evaluer_agent.py --mode agent      # same for agent mode
python scripts/evaluer_agent.py --mode agent --jeu telecomchurn   # 8 needs on the multi-table model
python scripts/evaluer_agent.py --mode agent --jeu telecomchurn-modele   # the same, model read directly
python scripts/evaluer_agent.py --mode agent --jeu telco-en   # 5 Telco needs written in English
python scripts/evaluer_agent.py --mode modification   # 6 edit requests, replayed
python scripts/evaluer_agent.py --mode mesures        # measure agent, 8 cases replayed (3 multi-table)
AUTOREPORT_TEST_MCP_DESKTOP=auto pytest -m mcp_powerbi   # DAX validated on a real Power BI Desktop
pytest -m live tests/test_agents_live.py          # one real agent run (need 1, ~5 Groq calls)
PBIR_SCHEMA_VALIDATION=1 pytest -m pbir_schema   # PBIR compliance (network + jsonschema)
```

Free quotas (December 2026): Groq ~100 requests/day and 8,000 tokens/minute per model;
Gemini **20 requests/day per model**. Evaluation harness, recordings and reference
figures: [docs/evaluation.md](docs/evaluation.md).

## Design principles

The **Power BI semantic model** is the source of truth: AutoReport reads it directly
(`--modele-semantique`), or goes through an approved JSON data dictionary
(`--dictionnaire`). Switching models needs no code change: the agents, the skills and the
generator stay generic.

- The LLM reasons on **canonical keys** and can only produce fields that exist in the
  model (anti-hallucination guard).
- **Real technical names vary** from one table to another (`prix` vs `prix_eur`…). Each
  concept lists its `alias`; `nlu/binding.py` matches the columns of the open model to
  the concepts (exact → normalized → approximate) and reports missing matches,
  ambiguities and collisions.
- Each visual type is a **skill** (`skills/<type>/`: `SKILL.md`, `template.json`,
  `tool.py`). Adding a type = one folder + one `TypeVisuel` value (see
  `skills/README.md`).
- AutoReport **downloads no data** and **manages no connections**: the semantic model is
  opened manually in Power BI Desktop. The only exception, on request
  (`--modele-desktop`): a local, read-only connection to the model already open, to
  validate DAX without reading data.

## TelecomChurn multi-table demo

The demo model `demo-autoReport2/TelecomChurn.pbip` has the tables `clients`, `usage` and
`operateurs`, with these relationships:

```text
usage.customer_id -> clients.customer_id
clients.telecom_partner -> operateurs.telecom_partner
```

`python scripts/evaluer_agent.py --mode agent --jeu telecomchurn` replays 8 needs on this
model (dictionary `tests/fixtures/dictionnaire_multi_tables.json`): 8/8 valid specs,
binding and PBIR schemas OK, relevance 1.00 / 1.00 / 1.00, 33 recorded calls. The visuals
take the axis from the `operateurs` table and the measures from `clients`, through the
model's relationships (`docs/evaluation.md`).

Supported visuals: `carte_kpi`, `bar_chart`, `line_chart`, `table`, `matrix`, `slicer`,
`donut`, `scatter` and `combo` (one skill each in `skills/`). The type is chosen from the
business request (the "Choix des visuels" rule, built by the `choix_visuel` skill); a new
type needs one skill folder and one `TypeVisuel` value (see `skills/README.md`).
