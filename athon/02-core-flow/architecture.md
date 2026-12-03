## Architecture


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
|  3. Parallel                                             |
│  3a. Classificatie                                        │
│  3b. Klant- en ordercontext ophalen                       │
│  4. Volledigheid controleren                             │
│  5. Prioriteit en besluit bepalen                        │
│  6. Toegestane mockactie uitvoeren                       │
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
