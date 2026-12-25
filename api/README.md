# API Layer

FastAPI HTTP and WebSocket layer for Isolate.

## Structure

- `main.py`: FastAPI application entrypoint, startup schema checks, auth/tour/enquiry endpoints, and router registration.
- `routers/`: Feature-scoped route modules (`admin.py`, `admin_qa.py`, `connections.py`, `copilot.py`, `meeting_intelligence.py`, `product_launch.py`, `event_social_campaign.py`, `notifications.py`, `reviews.py`, `enrichment.py`).
- `crud.py`: Async SQLAlchemy queries and persistence helpers.
- `auth.py` & `deps/auth.py`: Supabase JWT / legacy JWT verification and RBAC dependencies.
- `mailer.py`: Transactional SMTP email dispatch (password resets and landing-page enquiry replies).
