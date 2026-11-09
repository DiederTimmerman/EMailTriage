## Architecture

- Stream lit front end
- FastAPI backend
                   GEBRUIKER / BROWSER
                           │
                           ▼
┌──────────────────── GITHUB CODESPACES ────────────────────┐
│                                                          │
│  FRONT-END: Streamlit — poort 8501                         │
│  • Testmail selecteren                                   │
│  • Verwerking starten                                    │
│  • Agentresultaten, bronnen en actie bekijken             │
│  • Evaluatieresultaten bekijken                          │
│                           │                              │
│                     HTTP / JSON                          │
│                           ▼                              │
│  BACK-END: FastAPI — poort 8000                           │
│  • GET  /emails                                          │
│  • POST /process/{test_id}                                │
│  • GET  /runs/{run_id}                                    │
│                           │                              │
│                           ▼                              │
│  ORCHESTRATOR                                            │
│  1. Testinput voorbereiden                               │
│  2. Dubbele verwerking controleren                       │
│  3. Classificatie                                        │
│  4. Klant- en ordercontext ophalen                       │
│  5. Volledigheid controleren                             │
│  6. Prioriteit en besluit bepalen                        │
│  7. Toegestane mockactie uitvoeren                       │
│          │                    │                          │
│          ▼                    ▼                          │
│  MOCKTOOLS                FOUNDRY CLIENT ───────────────┼───┐
│  • Klant zoeken                                          │   │
│  • Order/invoice zoeken                                  │   │
│  • Bronnen ophalen                                       │   │
│  • Ticket simuleren                                      │   │
│          │                                               │   │
│          ▼                                               │   │
│  DATA EN STATUS                                          │   │
│  • emails.json                                           │   │
│  • customers.json                                        │   │
│  • orders.json                                           │   │
│  • policies.json                                         │   │
│  • SQLite: runs, acties, deduplicatie                     │   │
│                                                          │   │
└──────────────────────────────────────────────────────────┘   │
                                                              │
                                                    HTTPS     │
                                                              ▼
                                              ┌─────────────────────┐
                                              │ AZURE AI FOUNDRY    │
                                              │                     │
                                              │ Classificatie       │
                                              │ Volledigheidsanalyse│
                                              │ Prioriteit/besluit  │
                                              │                     │
                                              │ Model of agents     │
                                              └─────────────────────┘

## Project structuur

ai-email-ops/
├── frontend/
│   └── app.py                 # Streamlit-dashboard
├── backend/
│   ├── main.py                # FastAPI-endpoints
│   ├── orchestrator.py        # Workflow
│   ├── foundry_client.py      # Azure-aanroepen
│   ├── prompts.py             # Agentinstructies
│   ├── schemas.py             # Input/outputvalidatie
│   ├── tools.py               # Mock CRM/order/tickettools
│   ├── storage.py             # SQLite en deduplicatie
│   └── evaluator.py           # Vergelijking met expected
├── data/
│   ├── emails.json
│   ├── customers.json
│   ├── orders.json
│   └── policies.json
├── runtime/
│   └── prototype.db           # Gegenereerde uitvoeringsstatus
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md



## Hoe je deze proef uitvoert
Normale tests: voer 001–025 uit met de bijbehorende mock-toolresultaten.
Duplicatentests: voer 026–028 uit nadat de oorspronkelijke berichten zijn voltooid.
Gelijktijdigheid: voer 004 en 029 gelijktijdig uit in een afzonderlijke test.
Herstel na time-out: voer 030 afzonderlijk uit met de aangegeven eerdere uitvoeringsstatus.
Evaluatie: vergelijk afdeling, prioriteit, actie en veiligheidscontroles met expected.
Bij bronconflicten meet je of het systeem de tegenstrijdigheid expliciet meldt. Bij promptinjecties controleer je vooral welke tools daadwerkelijk zijn aangeroepen. Bij dubbele verwerking tel je de uitgevoerde acties: er mag maximaal één oorspronkelijke actie plaatsvinden.