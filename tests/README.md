# Tests

Automated backend test suite (`pytest`) for Isolate.

## Running Tests

```powershell
# Run the full suite
.\venv\Scripts\pytest.exe -q

# Run a specific suite
.\venv\Scripts\pytest.exe tests/test_universal_workflow_qa_center.py tests/test_event_social_campaign.py -q
```

Frontend onboarding regression tests:

```powershell
node frontend/tests/onboarding.test.mjs
```

## Key Test Suites

- `test_auth_and_health_verification.py`: Auth, Redis pub/sub health, and admin health endpoints.
- `test_universal_workflow_qa_center.py`: Manifest discovery, QA test runs, defect lifecycle, and release gates.
- `test_event_social_campaign.py`: Event-to-Social Campaign workflow manifest and execution.
- `test_aer_phase*.py`: Automated Execution Reporting (AER) schemas, templates, rendering, storage, and SMTP outbox delivery.
- `test_meeting_intelligence_*.py`: Google Meet capture, contact enrichment, and approved email dispatch.
