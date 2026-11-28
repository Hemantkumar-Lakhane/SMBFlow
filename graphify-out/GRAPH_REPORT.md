# Graph Report - SMBFlow  (2026-11-15)

## Corpus Check
- 367 files · ~555,977 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 19 file(s) not represented in the graph (top: .csv 10, (none) 3, .example 2)

## Summary
- 4609 nodes · 12492 edges · 191 communities (142 shown, 49 thin omitted)
- Extraction: 88% EXTRACTED · 12% INFERRED · 0% AMBIGUOUS · INFERRED: 1536 edges (avg confidence: 0.93)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `57806eb3`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- TokenData
- crud.py
- ToolConnection
- test_meeting_intelligence_node5b.py
- orchestrator.py
- meeting_intelligence.py
- RelationshipContact
- json
- test_meeting_intelligence_daily_briefing.py
- index.jsx
- useAuth
- helpers.js
- StateManager
- local_dev_tools.py
- LLMRouter
- pytest
- test_meeting_intelligence_node5a.py
- react
- post
- AuthContext.jsx
- WorkflowBuilder.jsx
- ToolRegistry
- Organization
- BaseModel
- WorkflowInstance
- App.jsx
- ApprovalItem
- test_football_agent_os.py
- package.json
- SMBFlow Complete Architecture Audit & Forensic System Analysis
- test_meeting_intelligence_node4.py
- os
- admin_qa.py
- test_industry_workflow_access.py
- WorkflowOrchestrator
- EmptyState
- UniversalWorkflowRunner.jsx
- RAGEngine
- SMBFlow Product & UX Specification
- api
- uuid
- AsyncSession
- test_product_launch.py
- copilot.py
- MeetMockSession
- enhance_image_prompt
- test_meeting_intelligence_modes.py
- test_meeting_intelligence_node1.py
- admin.py
- Base
- test_meeting_intelligence_node3.py
- test_custom_workflow_builder.py
- AutoEvalService
- GraphRAGEngine
- test_meeting_intelligence_contact_research.py
- CopilotPage
- Isolate / SMBFlow — Production Architecture, Real-Time Systems & Deployment Guide
- WorkflowSystemLogger
- SafeDict
- test_universal_workflow_qa_center.py
- RedisCache
- verify_setup.py
- key_vault.py
- GoogleWorkspaceConnector
- test_ai_workflow_copilot.py
- RunCostTracker
- RecallAIConnector
- experiments/graph_rag.py
- 🚀 SMBFlow — Intelligent Multi-Agent AI Operations & Workflow Platform
- OpsGridDashboard
- create_and_publish_custom_workflow
- run_contact_research
- re
- SMBFlow Design System & Theme Specification
- run_all_experiments.py
- run_latency_benchmark
- sys
- .research
- ImageRouter
- EPIManager
- test_meeting_intelligence_google_meet_capture.py
- main.py
- ContactResearcher
- test_complete_application.py
- Runtime Synthetic Email Data & Email Summarizer Testing Guide
- HardenedEPI
- Gradient
- GmailConnector
- test_admin_control_plane.py
- test_production_workflow_management.py
- get_org_with_details
- AdminWorkflowCatalog.jsx
- control_panel.py
- _run_workflow_with_dashboard
- mailer.py
- 2. Detailed Section-by-Section Modifications
- AuditEvent
- csv
- AdminOrganizations.jsx
- AdminWorkflowAssignments.jsx
- HubSpotConnector
- test_run_custom_workflow
- validate_tenant_config
- OutcomeTracker
- RedisPubSub
- SMBFlow Local Runbook
- BaseConnector
- ⚡ SMBFLOW
- execute_football_agent_os
- SMBFlow Paper Audit Report
- VisualBriefBuilder
- SlackConnector
- _AttrDict
- AdminUsageCost.jsx
- approve_email_draft
- AdminSubscriptions.jsx
- 📄 SMBFlow IEEE Research Paper Workspace
- get_current_user_from_token
- decide_approval_item
- .record
- Workflow Seed Data Guide
- generate_diagrams.py
- benchmark_routing_strategies
- AdminPlatformOverview.jsx
- Agent Detailed Breakdown
- Endpoints
- MockAsyncSession
- ConversationIngestionRecord
- Google OAuth 2.0 Integration Setup Guide
- LinkedIn OAuth 2.0 Integration Setup Guide
- CalibratedRiskScorer
- 2. Experimental Reproduction Instructions
- 19. Troubleshooting
- export_product_launch_campaign
- .build_cache_key
- SagaCompensationManager
- ResearchMockSession
- security_and_rate_limiting_middleware
- ai_generate_workflow
- SMBFlow — Architecture Specification
- SMBFlow Tool Connections & Integrations Architecture
- SMBFlow — Product Overview
- SMBFlow Security & Credential Vault Architecture
- 10. Multi-LLM Setup
- 8. Running Your First Workflow
- start.ps1
- workflow_catalog_to_dict
- SMBFlow — Development Guide
- HubSpot CRM Integration Guide
- Slack Integration Guide
- Medical Tourism Pilot #1 Specification
- 6. Installation & Setup
- 9. Admin Control Panel
- test_football_workflow_global_access_authorization
- ._calculate_agreement
- _RedactWebSocketTokenFilter
- Claims-to-Evidence Traceability Matrix
- _has_corroborating_context
- _redact_secrets
- SMBFlow Documentation
- SMBFlow Workflow Architecture & Runtime
- 11. Token & Cost Tracking
- 18. JSON Schema Reference
- 20. Environment Variables
- 7. Configuration Guide
- stop.ps1
- cli
- 2. How It Works
- 5. Prerequisites
- isolate_test_environment
- sample_audio_file
- vercel.json
- test_research_uncertain_matches_on_low_confidence_result
- test_name_only_contact_all_uncertain
- test_ai_talking_points_only_from_verified_facts

## God Nodes (most connected - your core abstractions)
1. `TokenData` - 298 edges
2. `useAuth()` - 112 edges
3. `WorkflowInstance` - 96 edges
4. `Organization` - 84 edges
5. `ApprovalItem` - 81 edges
6. `LLMRouter` - 79 edges
7. `react` - 78 edges
8. `Base` - 63 edges
9. `lucide-react` - 60 edges
10. `Button` - 59 edges

## Surprising Connections (you probably didn't know these)
- `7. Expected Structured Agent Output` --references--> `SummarizerAgent`  [INFERRED]
  docs/testing/RUNTIME_EMAIL_DATA.md → agents/agents.py
- `B. Malformed Message Test` --references--> `SummarizerAgent`  [INFERRED]
  docs/testing/RUNTIME_EMAIL_DATA.md → agents/agents.py
- `SECTION 24: EXTENSION POINTS FOR NEW WORKFLOWS` --references--> `ToolRegistry`  [INFERRED]
  SMBFlow_Architecture_Audit.md → agents/base_agent.py
- `Phase 5: Verification & Testing` --references--> `validate_dag()`  [INFERRED]
  SMBFlow_Architecture_Audit.md → core/dag_validator.py
- `Key Architectural Realities` --references--> `WorkflowOrchestrator`  [INFERRED]
  SMBFlow_Architecture_Audit.md → core/orchestrator.py

## Import Cycles
- 2-file cycle: `frontend/src/components/ui/ErrorState.jsx -> frontend/src/components/ui/index.jsx -> frontend/src/components/ui/ErrorState.jsx`

## Communities (191 total, 49 thin omitted)

### Community 0 - "TokenData"
Cohesion: 0.04
Nodes (84): assert_tenant_access(), get_tenant_filter(), TokenData, a2a_to_dict(), escalation_to_dict(), get_tenant(), list_escalations(), list_pending_a2a() (+76 more)

### Community 1 - "crud.py"
Cohesion: 0.03
Nodes (86): approve_workflow_release(), auto_assign_industry_workflows(), create_approval_item(), create_audit_event(), create_billing_plan(), create_credential(), create_custom_tool(), create_org_subscription() (+78 more)

### Community 2 - "ToolConnection"
Cohesion: 0.03
Nodes (46): connect_tool(), ConnectToolRequest, disconnect_tool(), exchange_google_oauth_code(), get_google_oauth_authorize_url(), get_tool_connection(), GoogleOAuthExchangeRequest, list_available_connectors() (+38 more)

### Community 3 - "test_meeting_intelligence_node5b.py"
Cohesion: 0.04
Nodes (47): _build_prep_identity(), _calculate_prep_block(), _compute_n5_status(), MeetingPrepBrief, MeetingPrepRequest, MeetingPrepRescheduleRequest, MeetingPrepResponse, _parse_meeting_dt() (+39 more)

### Community 4 - "orchestrator.py"
Cohesion: 0.06
Nodes (22): ComparisonAgent, CustomerOutreachAgent, CustomerSupportAgent, DiscoveryAgent, ExecutionAgent, HRAgent, HumanizerAgent, _load_prompt() (+14 more)

### Community 5 - "meeting_intelligence.py"
Cohesion: 0.05
Nodes (56): action_followup_draft(), ActionGeneratorResponse, AudioReference, _build_contact_memory_snapshot(), _to_memory_item(), _build_deterministic_followup_draft(), _build_deterministic_meeting_brief(), cancel_meeting_prep() (+48 more)

### Community 6 - "RelationshipContact"
Cohesion: 0.05
Nodes (34): BusinessContextResponse, BusinessContextUpdateRequest, CentralMemoryQueryRequest, CentralMemoryQueryResponse, get_business_context_endpoint(), query_central_memory_endpoint(), query_memory_alias_endpoint(), update_business_context_endpoint() (+26 more)

### Community 7 - "json"
Cohesion: 0.05
Nodes (8): _run_channel(), _tenant_channel(), _build_default_schema_for_dag(), get_all_workflow_manifests(), get_workflow_manifest(), _infer_category_and_scope(), generate_email_dataset(), main()

### Community 8 - "test_meeting_intelligence_daily_briefing.py"
Cohesion: 0.06
Nodes (34): _calc_scheduled_utc(), DailyBriefingConfigResponse, DailyBriefingConfigUpdateRequest, DailyBriefingGenerateRequest, DailyBriefingResponse, generate_daily_briefing_endpoint(), get_daily_briefing(), get_daily_briefing_config() (+26 more)

### Community 9 - "index.jsx"
Cohesion: 0.08
Nodes (66): Alert(), ALERT_STYLES, Badge(), BADGE_DOTS, BADGE_MAP, BTN_SIZES, BTN_VARIANTS, Button (+58 more)

### Community 10 - "useAuth"
Cohesion: 0.04
Nodes (46): WS_BASE, useServices(), AppShell(), NotificationCenter(), adminNav, ownerPrimaryNav, ownerSecondaryNav, Sidebar() (+38 more)

### Community 11 - "helpers.js"
Cohesion: 0.05
Nodes (55): eventColor(), eventSymbol(), LogLine(), LogTerminal(), getLayoutedElements(), NodePipeline(), nodeTypes, STATUS_CFG (+47 more)

### Community 12 - "StateManager"
Cohesion: 0.04
Nodes (22): create_tenant(), get_dashboard_data(), pattern_to_dict(), get_current_organization(), get_state_manager(), A2ARequest, AgentRun, AgentRunRecord (+14 more)

### Community 13 - "local_dev_tools.py"
Cohesion: 0.04
Nodes (37): 2. Synthetic Email Data vs. Real Gmail, Adding New Seed Data for Future Workflows, account_based_campaign_get_data(), account_signal_get_data(), case_study_get_data(), crm_get_synthetic_leads(), email_get_synthetic_messages(), finance_get_employees() (+29 more)

### Community 14 - "LLMRouter"
Cohesion: 0.04
Nodes (6): _analyze_webhook_payload_background(), _generate_summary_text(), _extract_provider(), LLMCall, LLMProviderUnavailableError, LLMRouter

### Community 15 - "pytest"
Cohesion: 0.07
Nodes (27): CommitmentExtraction, ConversationIngestRequest, extract_structured_intelligence(), ingest_conversation_core(), PersonExtraction, process_conversation(), ProcessConversationRequest, StructuredExtraction (+19 more)

### Community 16 - "test_meeting_intelligence_node5a.py"
Cohesion: 0.06
Nodes (25): FollowupDraftActionRequest, FollowupDraftRequest, ApprovedSendMockSession, _build_test_run(), test_disconnected_google_workspace(), test_double_click_retry_idempotency(), test_missing_recipient_blocks_send(), test_no_send_before_approval() (+17 more)

### Community 17 - "react"
Cohesion: 0.06
Nodes (35): SquircleDock(), normalizeToolKey(), ToolLogo(), Crosshair(), ErrorState(), GlowExpandButton(), GradientWave, GradientWaveProps (+27 more)

### Community 18 - "post"
Cohesion: 0.07
Nodes (33): create_workflow_instance(), get_budget_settings(), get_workflow_instance(), log_event(), update_workflow_status(), _apply_field_mappings(), broadcast_event(), create_tenant() (+25 more)

### Community 19 - "AuthContext.jsx"
Cohesion: 0.07
Nodes (45): emitSessionExpired(), listeners, onSessionExpired(), API_BASE, apiCall(), autoInvalidateOnMutation(), CACHEABLE_ENDPOINTS, clientCache (+37 more)

### Community 20 - "WorkflowBuilder.jsx"
Cohesion: 0.06
Nodes (46): Input(), Select(), Textarea(), AdminPlans(), PlanCard(), PlanModal(), STATUS_COLORS, WorkflowModal() (+38 more)

### Community 21 - "ToolRegistry"
Cohesion: 0.05
Nodes (32): ToolRegistry, ToolResult, GenericRESTConnector, StripeConnector, build_registry(), index_tools_in_rag(), _register_generic_tools(), _register_gmail_tools() (+24 more)

### Community 22 - "Organization"
Cohesion: 0.08
Nodes (24): assert_workflow_access(), get_admin_platform_metrics(), list_organizations_with_details(), list_tenant_workflows(), _dag_to_catalog_entry(), sync_plan_entitlements_for_new_workflows(), sync_workflow_catalog(), BillingPlan (+16 more)

### Community 23 - "BaseModel"
Cohesion: 0.05
Nodes (43): build_token_for_user(), hash_password(), LoginRequest, SignupRequest, _to_bcrypt_bytes(), TokenResponse, UserInDB, verify_password() (+35 more)

### Community 24 - "WorkflowInstance"
Cohesion: 0.08
Nodes (30): approve_campaign_visual(), create_custom_campaign_visual(), create_product_launch_campaign(), CreateCampaignRequest, CreateVisualRequest, delete_campaign_visual(), edit_campaign_visual(), EditVisualRequest (+22 more)

### Community 25 - "App.jsx"
Cohesion: 0.07
Nodes (50): AdminAssistant, AdminAuditLog, AdminExceptions, AdminInvoices, AdminModelCatalog, AdminOrganizations, AdminOrgDetail, AdminPlans (+42 more)

### Community 26 - "ApprovalItem"
Cohesion: 0.08
Nodes (16): require_admin(), require_any_auth(), get_admin_user(), get_auth_user(), approve_access_request(), list_notifications(), mark_all_notifications_read(), mark_notification_read() (+8 more)

### Community 27 - "test_football_agent_os.py"
Cohesion: 0.05
Nodes (23): _detect_cycles(), dfs(), validate_dag(), ValidationResult, calculate_football_match(), football_match_player_club(), SECTION 27: NEW WORKFLOW IMPLEMENTATION CONTRACT, anyio_backend() (+15 more)

### Community 28 - "package.json"
Cohesion: 0.05
Nodes (48): dependencies, class-variance-authority@^0.7.0, clsx@^2.1.1, dagre@^0.8.5, dompurify@^3.4.2, framer-motion@^11.3.0, lucide-react@^0.400.0, @monaco-editor/react@^4.6.0 (+40 more)

### Community 29 - "SMBFlow Complete Architecture Audit & Forensic System Analysis"
Cohesion: 0.04
Nodes (45): VerificationAgent, _prune_context_for_storage(), 10.1 In-Memory vs. Database Division, 10.2 JSONB Context Pruning (`_prune_context_for_storage`), 17.1 Purpose & Execution, 17.2 Verification & Inspection, 4.1 CLI Execution Call Chain, 4.2 Web API Startup Call Chain (`api/main.py`) (+37 more)

### Community 30 - "test_meeting_intelligence_node4.py"
Cohesion: 0.09
Nodes (21): approval_item_to_dict(), ActionGeneratorRequest, _classify_commitment_owner(), _format_due_date_display(), process_action_generator(), ActionGeneratorMockSession, _build_test_run(), test_action_generator_action_center_integration() (+13 more)

### Community 31 - "os"
Cohesion: 0.06
Nodes (22): decode_token(), get_supabase_jwks(), get_supabase_jwt_secret(), _verify_supabase_jwks(), _verify_supabase_token_online(), get_supabase_jwt_secret(), require_authenticated_user(), require_org_admin() (+14 more)

### Community 32 - "admin_qa.py"
Cohesion: 0.09
Nodes (24): create_workflow_defect(), get_workflow_catalog_by_key(), approve_workflow_release(), create_defect(), create_workflow_draft(), CreateDraftRequest, disable_workflow_qa(), evaluate_release_gates() (+16 more)

### Community 33 - "test_industry_workflow_access.py"
Cohesion: 0.15
Nodes (29): check_org_workflow_access(), get_available_workflows_for_org(), get_org_billing_summary(), record_usage(), anyio_backend(), _assign(), _entitle(), _jsonb_sqlite() (+21 more)

### Community 35 - "EmptyState"
Cohesion: 0.09
Nodes (35): EmptyState(), actionColor(), AdminAuditLog(), EventRow(), timeAgo(), AdminExceptions(), FailureRow(), PolicyRow() (+27 more)

### Community 36 - "UniversalWorkflowRunner.jsx"
Cohesion: 0.07
Nodes (20): VerticalStepper(), applyMeetingRunState(), AudioUploadField(), computeDatePreset(), downloadCampaignAsset(), executeActivePipeline(), formatBytes(), formatDateReadable() (+12 more)

### Community 37 - "RAGEngine"
Cohesion: 0.07
Nodes (6): _store_human_correction_rag(), _get_embedding(), _load_local_encoder(), RAGEngine, 8.1 Template Placeholder Map, SECTION 16: MEMORY & CONTINUOUS LEARNING MECHANISM

### Community 38 - "SMBFlow Product & UX Specification"
Cohesion: 0.05
Nodes (39): 10. Recommended Navigation & Hierarchy, 11. Industry Expectations for B2B Operations, 12. Exact Content/Data by Page, 13. What NOT to Expose Prominently, 1. Primary User Personas & Goals, 1. Shared SMBFlow Application Shell, 2. Main Daily User Journey, 2. SMB Owner Home Dashboard (COMPLETED - CURRENT PHASE) (+31 more)

### Community 39 - "api"
Cohesion: 0.06
Nodes (38): build, command, container_name, depends_on, environment, volumes, context, dockerfile (+30 more)

### Community 40 - "uuid"
Cohesion: 0.14
Nodes (23): generate_expenses(), main(), random_employee(), generate_appointments(), generate_patients(), main(), generate_buyers(), generate_leases() (+15 more)

### Community 41 - "AsyncSession"
Cohesion: 0.09
Nodes (27): agent_run_record_to_dict(), audit_event_to_dict(), get_usage_summary(), usage_record_to_dict(), workflow_assignment_to_dict(), check_workflow_access(), get_audit_log(), get_builder_tools_library() (+19 more)

### Community 42 - "test_product_launch.py"
Cohesion: 0.10
Nodes (17): extract_brief_with_ai(), ExtractBriefRequest, get_product_launch_campaign(), test_campaign_visual_failed_generation(), test_extract_brief_ai_success(), test_extract_brief_empty_input(), test_extract_brief_null_product_name_and_null_provenance(), test_extract_brief_provider_failure() (+9 more)

### Community 43 - "copilot.py"
Cohesion: 0.11
Nodes (17): ActionCTA, _build_contextual_followups(), ChatMessage, ContextUploadResponse, copilot_chat(), CopilotChatRequest, CopilotChatResponse, ExecutionNode (+9 more)

### Community 44 - "MeetMockSession"
Cohesion: 0.11
Nodes (12): recall_webhook_handler(), MeetMockSession, MockFastAPIRequest, test_capture_disabled_not_configured(), test_duplicate_webhook_id_transport_deduplication(), test_duplicate_webhook_no_duplicate_processing(), test_recall_webhook_bot_status_change_lifecycle(), test_recall_webhook_recording_events() (+4 more)

### Community 45 - "enhance_image_prompt"
Cohesion: 0.10
Nodes (13): enhance_image_prompt(), _get_platform_key(), _get_role_direction(), _normalize_style(), _normalize_tone(), AgentSecurityFirewall, SecurityEvaluation, SecurityViolationError (+5 more)

### Community 46 - "test_meeting_intelligence_modes.py"
Cohesion: 0.06
Nodes (14): get_current_user(), _resolve_org_context(), setup_module(), test_audio_upload_invalid_extension(), test_audio_upload_missing_recording_rejected(), test_audio_upload_valid_mpeg_file(), test_audio_upload_valid_wav_file(), test_google_meet_authorize_url_endpoint() (+6 more)

### Community 47 - "test_meeting_intelligence_node1.py"
Cohesion: 0.10
Nodes (13): AudioUploadResponse, capture_conversation(), ConversationCaptureRequest, _sanitize_filename(), upload_audio_recording(), test_manual_capture_regression(), MockAsyncSession, test_capture_conversation_all_six_fields_success() (+5 more)

### Community 48 - "admin.py"
Cohesion: 0.15
Nodes (27): update_billing_plan(), _audit(), deactivate_user(), get_models(), get_providers(), invite_user(), OrgSuspendRequest, OrgUpdateRequest (+19 more)

### Community 49 - "Base"
Cohesion: 0.13
Nodes (17): create_patient_intake(), DraftCommunicationRequest, generate_coordinator_communication_draft(), InquiryIntakeRequest, list_medical_cases(), normalize_medical_quote(), QuoteNormalizationRequest, Base (+9 more)

### Community 50 - "test_meeting_intelligence_node3.py"
Cohesion: 0.16
Nodes (11): CentralMemoryRequest, process_central_memory(), _build_mock_workflow_instance(), CentralMemoryMockSession, test_central_memory_cross_tenant_isolation(), test_central_memory_idempotency_prevents_duplicates(), test_central_memory_node3_success(), test_central_memory_refuses_when_node2_incomplete() (+3 more)

### Community 51 - "test_custom_workflow_builder.py"
Cohesion: 0.08
Nodes (9): _jsonb_sqlite(), _make_sqlite_engine(), admin_headers(), anyio_backend(), client(), compile_jsonb_sqlite(), test_custom_workflow_creation_and_auto_assignment(), test_dag_cycle_detection() (+1 more)

### Community 52 - "AutoEvalService"
Cohesion: 0.10
Nodes (6): apply_auto_eval_suggestion(), AutoEvalApplyRequest, AutoEvalRunRequest, dismiss_auto_eval_suggestion(), run_auto_eval(), AutoEvalService

### Community 54 - "test_meeting_intelligence_contact_research.py"
Cohesion: 0.10
Nodes (12): _dedup_facts(), _identity_score(), test_correct_result_verified_with_company(), test_cricketer_same_name_not_verified(), test_dedup_facts_removes_near_duplicates(), test_goldman_sachs_executive_same_name_not_verified(), test_identity_score_high_when_name_and_company_match(), test_identity_score_low_for_unrelated_snippet() (+4 more)

### Community 55 - "CopilotPage"
Cohesion: 0.12
Nodes (20): ADMIN_QUICK_ACTIONS, AdminAssistant(), FormattedMessage(), renderFormattedInline(), AdminSystemHealth(), OverallBanner(), ServiceCard(), STATUS_META (+12 more)

### Community 56 - "Isolate / SMBFlow — Production Architecture, Real-Time Systems & Deployment Guide"
Cohesion: 0.07
Nodes (26): 1. Executive Summary & Production Readiness, 2.1 Dynamic Protocol & Hostname Auto-Detection, 2.2 Reverse Proxy Configuration (Nginx / Cloudflare / Traefik), 2.3 Resilient Connection Lifecycle, 2. Real-Time WebSockets in Production (`wss://`), 3.1 TLS-Encrypted Cloud Redis (`rediss://`), 3.2 Horizontal Scaling Across Backend Replicas, 3.3 Zero-Crash In-Memory Fallback (+18 more)

### Community 57 - "WorkflowSystemLogger"
Cohesion: 0.12
Nodes (5): AgentLog, FeatureUsageLog, WorkflowSystemLogger, Integration Reality Breakdown, SECTION 13: INTEGRATION & TOOL CONNECTOR ARCHITECTURE

### Community 58 - "SafeDict"
Cohesion: 0.08
Nodes (12): DraftingAgent, SafeDict, How It Works Step-by-Step, Phase 1: Specification & Design, Phase 2: Configuration & Business Rules, Phase 3: DAG & Prompt Construction, Phase 4: Mock Data & Tool Connectors, Phase 5: Verification & Testing (+4 more)

### Community 59 - "test_universal_workflow_qa_center.py"
Cohesion: 0.11
Nodes (12): admin_headers(), compile_jsonb_sqlite(), member_headers(), test_db(), test_defect_and_retest_lifecycle(), test_draft_isolation_and_execution_guard(), test_manifest_discovery_and_inventory(), test_qa_dashboard_metrics() (+4 more)

### Community 60 - "RedisCache"
Cohesion: 0.15
Nodes (3): RedisCache, test_redis_cache_delete_pattern(), test_redis_cache_set_get_delete()

### Community 61 - "verify_setup.py"
Cohesion: 0.13
Nodes (9): verify_recall_webhook_signature(), generate_oauth_state(), _get_signing_key(), verify_oauth_state(), make_recall_svix_headers(), test_verify_recall_webhook_signature_official_mechanism(), test_oauth_state_generation_and_verification(), test_oauth_state_tamper_detection() (+1 more)

### Community 62 - "key_vault.py"
Cohesion: 0.10
Nodes (8): _build_multi_fernet(), mask_credentials(), rotate_encryption(), test_credential_encryption_and_masking(), test_payload_size_limit(), test_rate_limiter_auth_route(), test_security_headers_present(), test_mask_credentials()

### Community 64 - "test_ai_workflow_copilot.py"
Cohesion: 0.12
Nodes (11): admin_headers(), anyio_backend(), client(), compile_jsonb_sqlite(), test_ai_workflow_api_endpoint(), test_ai_workflow_synthesis_logic(), test_copilot_dynamic_prompts_endpoint(), test_copilot_greeting_no_fake_pipeline() (+3 more)

### Community 65 - "RunCostTracker"
Cohesion: 0.10
Nodes (8): _recover_truncated_json(), BudgetExceededError, RunCostTracker, 12.1 Multi-Tier Model Architecture, 12.2 Budget Governor Optimization Levels, 12.3 Real-Time Cost Tracking & Circuit Breaker, SECTION 12: LLM ROUTING & FINOPS GOVERNOR, SECTION 21: ERROR HANDLING & FAILURE MODES

### Community 67 - "experiments/graph_rag.py"
Cohesion: 0.15
Nodes (5): build_enterprise_knowledge_graph(), evaluate_retrieval(), HybridGraphRAGEngine, KnowledgeEdge, KnowledgeNode

### Community 68 - "🚀 SMBFlow — Intelligent Multi-Agent AI Operations & Workflow Platform"
Cohesion: 0.09
Nodes (21): 🎯 1. Executive Summary & Problem-Solution Fit, 💡 2. Key Architectural Novelties (Why SMBFlow Wins), 🧠 3. Intelligent Task Routing & LiteLLM Cost Optimization, 🔹 4-Level Budget Governor, ⚙️ 4. Multi-Agent Lifecycle & Business Logic, 🏛️ 5. Full System Architecture, ⚡ 6. Core Platform Features, 💼 7. Live Demo Workflows (+13 more)

### Community 70 - "create_and_publish_custom_workflow"
Cohesion: 0.12
Nodes (16): assign_workflow_to_org(), billing_plan_to_dict(), get_billing_plan_by_slug(), list_billing_plans(), activate_organization(), approve_workflow_access_request(), assign_workflow(), create_and_publish_custom_workflow() (+8 more)

### Community 71 - "run_contact_research"
Cohesion: 0.19
Nodes (11): ContactResearchRequest, run_contact_research(), _build_session(), test_endpoint_force_refresh_bypasses_cache(), test_endpoint_idempotency_reuses_cache(), test_endpoint_logs_audit_event(), test_endpoint_persists_results_in_context(), test_endpoint_rejects_cross_tenant() (+3 more)

### Community 72 - "re"
Cohesion: 0.16
Nodes (9): _agent_type_to_canvas_type(), _assign_positions(), _build_final_response(), _call_llm_for_dag(), _clean_slug(), _extract_json(), generate_workflow_from_prompt(), _keyword_based_generator() (+1 more)

### Community 73 - "SMBFlow Design System & Theme Specification"
Cohesion: 0.10
Nodes (20): 1. Brand Identity & Principles, 1. Integration / Marketplace Card, 2. Color Palette & Design Tokens, 2. Status Badges, 3. Primary Buttons, 3. Typography, 4. Components & Patterns, 4. Secondary / Ghost Buttons (+12 more)

### Community 74 - "run_all_experiments.py"
Cohesion: 0.21
Nodes (12): AdaptiveHITLController, bootstrap_ci(), main(), run_adaptive_hitl_benchmark(), run_epi_scaling_benchmark(), run_graphrag_ablation(), run_main_workflow_evaluation(), run_model_routing_benchmark() (+4 more)

### Community 75 - "run_latency_benchmark"
Cohesion: 0.18
Nodes (6): CapabilityTokenIssuer, ExecutionToken, PolicyRule, TypedPolicyEngine, run_adversarial_suite(), run_latency_benchmark()

### Community 76 - "sys"
Cohesion: 0.15
Nodes (8): check_status(), main(), run_seeder(), main(), seed_workflow_scope(), log(), main(), run_cmd()

### Community 77 - ".research"
Cohesion: 0.14
Nodes (8): _extract_source_name(), _generate_talking_points(), _make_fact(), _make_talking_point(), _make_uncertain(), test_mixed_results_only_matching_company_verified(), test_research_returns_no_results_on_empty_serper_response(), test_research_verified_facts_on_high_confidence_result()

### Community 80 - "test_meeting_intelligence_google_meet_capture.py"
Cohesion: 0.16
Nodes (9): capture_google_meet(), GoogleMeetCaptureRequest, GoogleMeetCaptureResponse, _resolve_recall_connector(), validate_google_meet_url(), test_invalid_urls_rejected(), test_recall_api_failure_handled(), test_recall_bot_creation_success() (+1 more)

### Community 81 - "main.py"
Cohesion: 0.20
Nodes (6): api(), check_config(), dashboard(), list_workflows(), trigger(), verify_evidence()

### Community 82 - "ContactResearcher"
Cohesion: 0.12
Nodes (7): ContactResearcher, test_ai_talking_points_labelled(), test_no_fabrication_when_llm_fails(), test_research_returns_unavailable_when_no_key(), test_researcher_available_when_key_set(), test_researcher_unavailable_when_no_key(), test_source_provenance_on_every_fact()

### Community 83 - "test_complete_application.py"
Cohesion: 0.26
Nodes (10): create_access_token(), setup_models(), _init(), test_auth_login_and_token_validation(), test_client_workspaces_and_tools(), test_hitl_notifications_and_copilot(), test_operational_runs(), test_platform_health_and_admin_ops() (+2 more)

### Community 84 - "Runtime Synthetic Email Data & Email Summarizer Testing Guide"
Cohesion: 0.12
Nodes (16): 1. Why Synthetic Email Data Exists, 3. Architecture Diagrams, 4. Dataset Location & Regeneration, 5. Dataset Structure, 6. Triggering the Email Summarizer Workflow, 7. Expected Structured Agent Output, 8. Testing Edge Cases, 9. Security & Isolation Rules (+8 more)

### Community 86 - "Gradient"
Cohesion: 0.17
Nodes (3): Gradient, MiniGl, normalizeColor()

### Community 88 - "test_admin_control_plane.py"
Cohesion: 0.18
Nodes (11): admin_headers(), anyio_backend(), client(), compile_jsonb_sqlite(), org_user_headers(), test_billing_and_usage(), test_db_session(), test_organization_lifecycle() (+3 more)

### Community 89 - "test_production_workflow_management.py"
Cohesion: 0.15
Nodes (8): admin_headers(), compile_jsonb_sqlite(), member_headers(), test_admin_permanent_deletion_and_access_restriction(), test_admin_workflow_testing_center_modes(), test_db(), test_duplicate_workflow_reconciliation_and_catalog(), test_meeting_intelligence_real_summarize()

### Community 90 - "get_org_with_details"
Cohesion: 0.20
Nodes (13): get_billing_plan(), get_org_subscription(), get_org_with_details(), get_org_workflow_assignments(), org_subscription_to_dict(), update_org_subscription(), create_subscription(), fix_all_org_assignments() (+5 more)

### Community 91 - "AdminWorkflowCatalog.jsx"
Cohesion: 0.14
Nodes (11): AdminWorkflowCatalog(), CATEGORIES, CATEGORY_STYLES, INDUSTRIES, INDUSTRY_LABELS, SCOPE_COLORS, ScopeBadge(), SCOPES (+3 more)

### Community 93 - "_run_workflow_with_dashboard"
Cohesion: 0.15
Nodes (3): dashboard(), _run_workflow_with_dashboard(), trigger()

### Community 94 - "mailer.py"
Cohesion: 0.23
Nodes (6): app_base_url(), dev_token_inspection_enabled(), _env(), is_email_configured(), is_production(), send_password_reset_email()

### Community 95 - "2. Detailed Section-by-Section Modifications"
Cohesion: 0.13
Nodes (14): 1. Summary of Structural & Architectural Changes, 2. Detailed Section-by-Section Modifications, 3. Visual Assets Overhaul, Abstract, References, Section I: Introduction, Section II: Related Work and Gap Analysis, Section III: Threat Model and Problem Formulation (+6 more)

### Community 96 - "AuditEvent"
Cohesion: 0.19
Nodes (8): approve_product_launch_post(), PostApprovalRequest, reject_product_launch_post(), update_product_launch_post(), UpdatePostRequest, AuditEvent, test_human_approval_gating(), test_update_product_launch_post()

### Community 97 - "csv"
Cohesion: 0.49
Nodes (10): main(), plot_adaptive_hitl(), plot_baselines_success_safety(), plot_cost_quality_tradeoff(), plot_epi_scaling(), plot_graphrag_ablation(), plot_latency_breakdown(), plot_risk_calibration_and_roc() (+2 more)

### Community 98 - "AdminOrganizations.jsx"
Cohesion: 0.22
Nodes (9): AdminOrganizations(), CreateOrgModal(), INDUSTRY_OPTIONS, OrgActions(), planBadge(), statusBadge(), timeAgo(), TrialBadge() (+1 more)

### Community 99 - "AdminWorkflowAssignments.jsx"
Cohesion: 0.24
Nodes (9): AccessRequestsView(), AdminWorkflowAssignments(), AssignCell(), INDUSTRY_LABELS, industryLabel(), MatrixView(), OrgFocusView(), Section() (+1 more)

### Community 101 - "test_run_custom_workflow"
Cohesion: 0.21
Nodes (8): delete_workflow_catalog_entry(), get_workflow_catalog_entry(), update_workflow_catalog_entry(), delete_catalog_entry(), test_run_custom_workflow(), unassign_workflow(), update_workflow_lifecycle(), WorkflowTestRunRequest

### Community 102 - "validate_tenant_config"
Cohesion: 0.26
Nodes (5): ConfigValidationResult, _find_placeholder_fields(), _get_nested(), validate_tenant_config(), ValidationIssue

### Community 105 - "SMBFlow Local Runbook"
Cohesion: 0.15
Nodes (12): 1. One-Time Setup, 1. Start the Database Infrastructure, 2. Daily Application Launch, 2. Start the FastAPI Backend, 3. Start the React Frontend, 4. Access the Application, 5. API Testing & Documentation, Manual Step-by-Step Setup (+4 more)

### Community 107 - "⚡ SMBFLOW"
Cohesion: 0.15
Nodes (12): 14. React Dashboard, 15. Adding a New Client, 16. Adding a New Industry Module, 1. What SMBFlow Does, 3. Architecture Overview, 4. Project Structure, Pages, Quick Reference Card (+4 more)

### Community 108 - "execute_football_agent_os"
Cohesion: 0.23
Nodes (6): execute_football_agent_os(), execute_legal_injury_claim(), execute_meeting_intelligence_automation(), FootballAgentRequest, LegalInjuryRequest, MeetingIntelligenceRequest

### Community 109 - "SMBFlow Paper Audit Report"
Cohesion: 0.17
Nodes (11): 1. Unsupported Empirical Claims, 2.1 Imprecise Security Phrasing in Theorem 1, 2.2 Truncation Attack Vulnerability, 2.3 Notation Inconsistency between Algorithm 1 and Equation (12), 2. Mathematical & Cryptographic Weaknesses, 3. Undefined & Unreported Metrics, 4. Qualitative Checklist masquerading as Comparative Evaluation, 5. Bibliographic & Citation Audit (+3 more)

### Community 110 - "VisualBriefBuilder"
Cohesion: 0.24
Nodes (3): VisualBriefBuilder, test_visual_brief_builder_role_and_platform_composition(), test_visual_brief_builder_source_priority()

### Community 112 - "_AttrDict"
Cohesion: 0.18
Nodes (7): _AttrDict, 6.1 DAG Representation, 6.2 Node Execution & State Passing, 6.3 Edge Evaluation & Conditional Branching, 6.4 Event-Driven Suspension (Zero Polling), 6.5 The Reflexion Self-Healing Loop, SECTION 6: WORKFLOW / DAG ENGINE AUDIT

### Community 113 - "AdminUsageCost.jsx"
Cohesion: 0.40
Nodes (10): AdminUsageCost(), DAYS_OPTIONS, fmt(), fmtCost(), fmtTokens(), MetricCard(), OrgUsageTable(), loadOrg() (+2 more)

### Community 114 - "approve_email_draft"
Cohesion: 0.27
Nodes (7): get_email_queue_item(), update_email_queue_item(), approve_email_draft(), edit_email_draft(), EmailQueueDecision, EmailQueueUpdate, reject_email_draft()

### Community 115 - "AdminSubscriptions.jsx"
Cohesion: 0.33
Nodes (7): AdminSubscriptions(), EditSubModal(), fmt(), STATUS_META, StatusBadge(), TrialCountdown(), trialDaysLeft()

### Community 116 - "📄 SMBFlow IEEE Research Paper Workspace"
Cohesion: 0.20
Nodes (9): 🔬 Core Research Question, 🖼️ Figures Generated, ⚙️ How to Compile the Paper, 🛠️ Implemented Codebase Components Used as Evidence, 📚 References & Bibliography Source, 🎯 Research Paper Objective, 📄 SMBFlow IEEE Research Paper Workspace, 📊 Status of Experiments & Evaluation (+1 more)

### Community 117 - "get_current_user_from_token"
Cohesion: 0.22
Nodes (4): get_current_user(), get_current_user_from_token(), _redis_channel_relay(), websocket_endpoint()

### Community 118 - "decide_approval_item"
Cohesion: 0.22
Nodes (3): ApprovalDecisionRequest, decide_approval_item(), list_reviews()

### Community 119 - ".record"
Cohesion: 0.22
Nodes (6): CallRecord, 12. EPI Evidence & Audit Trail, Evidence in the Dashboard, How EPI Is Integrated, Viewing Evidence, What Each `.epi` File Contains

### Community 120 - "Workflow Seed Data Guide"
Cohesion: 0.22
Nodes (8): Data Quality Checklist, Generating Seed Data, Implemented Workflows & Required Seed Files, Integrated into `start.ps1`, One‑Time Generation, Overview, Running a Workflow Locally, Workflow Seed Data Guide

### Community 121 - "generate_diagrams.py"
Cohesion: 0.47
Nodes (5): draw_architecture(), draw_governance_flow(), draw_pipeline(), main(), save_fig()

### Community 122 - "benchmark_routing_strategies"
Cohesion: 0.28
Nodes (3): benchmark_routing_strategies(), ConstrainedModelRouter, ModelProfile

### Community 123 - "AdminPlatformOverview.jsx"
Cohesion: 0.39
Nodes (7): AdminPlatformOverview(), fmt(), fmtCost(), KpiCard(), RunBadge(), SectionHeader(), timeAgo()

### Community 125 - "Agent Detailed Breakdown"
Cohesion: 0.25
Nodes (7): get_activity_log(), get_communication_history(), 2. Reasoning Agent, 3. Drafting Agent, 4. Verification Agent, Agent Detailed Breakdown, SECTION 7: SIX-AGENT ARCHITECTURE

### Community 126 - "Endpoints"
Cohesion: 0.22
Nodes (9): 13. API Reference, Analytics, Endpoints, Escalations, Evidence, System, Tenants, Webhooks (+1 more)

### Community 128 - "ConversationIngestionRecord"
Cohesion: 0.29
Nodes (5): extract_recall_transcript_text(), get_google_meet_status(), GoogleMeetStatusResponse, _process_recall_recording_core(), ConversationIngestionRecord

### Community 129 - "Google OAuth 2.0 Integration Setup Guide"
Cohesion: 0.25
Nodes (7): 1. Prerequisites & Portal Navigation, 2. Enable Required Google APIs, 3. Configure OAuth Consent Screen, 4. Create OAuth 2.0 Client Credentials, 5. Configure SMBFlow `.env`, 6. Verification, Google OAuth 2.0 Integration Setup Guide

### Community 130 - "LinkedIn OAuth 2.0 Integration Setup Guide"
Cohesion: 0.25
Nodes (7): 1. Prerequisites & Portal Navigation, 2. App Creation, 3. Enable Required Products, 4. Register Canonical Redirect URI, 5. Retrieve Client Credentials & Configure `.env`, 6. Verification, LinkedIn OAuth 2.0 Integration Setup Guide

### Community 132 - "2. Experimental Reproduction Instructions"
Cohesion: 0.25
Nodes (7): 1. Directory Structure, 2. Experimental Reproduction Instructions, 3. Experimental Parameters & Seeds, Prerequisites, Single-Command Reproduction, SMBFlow Experimental Benchmark Suite & Reproduction Guide, Step-by-Step Reproduction

### Community 133 - "19. Troubleshooting"
Cohesion: 0.25
Nodes (8): 19. Troubleshooting, Agent produces invalid JSON, "All models failed", "DAG not found", Database connection refused, EPI recorder not found, Frontend can't reach API, "LLM config not found"

### Community 134 - "export_product_launch_campaign"
Cohesion: 0.29
Nodes (3): export_product_launch_campaign(), list_product_launch_campaigns(), test_export_product_launch_campaign()

### Community 139 - "ai_generate_workflow"
Cohesion: 0.33
Nodes (3): ai_generate_workflow(), AIWorkflowGenerateRequest, _validate_dag_graph()

### Community 140 - "SMBFlow — Architecture Specification"
Cohesion: 0.33
Nodes (5): 1. High-Level Stack, 2. Authentication & Roles, 3. Tool Connection Architecture, 4. Reusable Agent Capabilities, SMBFlow — Architecture Specification

### Community 141 - "SMBFlow Tool Connections & Integrations Architecture"
Cohesion: 0.33
Nodes (5): 1. Core Architecture Principles, 2. Supported Providers & Capabilities, 3. Canonical OAuth 2.0 Lifecycle, 4. Workflow Capability Check, SMBFlow Tool Connections & Integrations Architecture

### Community 142 - "SMBFlow — Product Overview"
Cohesion: 0.33
Nodes (5): 1. Product Vision, 2. Core Mental Model, 3. Dynamic Verticals & Modules, 4. Key Differentiators, SMBFlow — Product Overview

### Community 143 - "SMBFlow Security & Credential Vault Architecture"
Cohesion: 0.33
Nodes (5): 1. Zero Credential Exposure, 2. MultiFernet AES Credential Vault, 3. HMAC OAuth State Integrity, 4. Multi-Tenant & Scope Isolation, SMBFlow Security & Credential Vault Architecture

### Community 144 - "10. Multi-LLM Setup"
Cohesion: 0.33
Nodes (6): 10. Multi-LLM Setup, Fallback Chains, Model Tiers, Per-Client Model Overrides, Supported Providers (LiteLLM model string format), Switching Models

### Community 145 - "8. Running Your First Workflow"
Cohesion: 0.33
Nodes (6): 8. Running Your First Workflow, Checking Results, The Manual Signal, Triggering via the API, Triggering via the Dashboard, What Happens When You Trigger

### Community 146 - "start.ps1"
Cohesion: 0.60
Nodes (5): Ensure-PortReadyForProject(), Get-PortProcess(), Stop-ProjectProcessSafely(), Test-ProjectProcess(), Wait-ForPortRelease()

### Community 147 - "workflow_catalog_to_dict"
Cohesion: 0.40
Nodes (4): workflow_catalog_to_dict(), create_catalog_entry(), get_applicable_workflows_for_org(), WorkflowCatalogCreateRequest

### Community 148 - "SMBFlow — Development Guide"
Cohesion: 0.40
Nodes (4): 1. Prerequisites, 2. Environment Variables (.env), 3. Quick Start, SMBFlow — Development Guide

### Community 149 - "HubSpot CRM Integration Guide"
Cohesion: 0.40
Nodes (4): Capabilities, Configuration, HubSpot CRM Integration Guide, Overview

### Community 150 - "Slack Integration Guide"
Cohesion: 0.40
Nodes (4): Capabilities, Configuration, Overview, Slack Integration Guide

### Community 151 - "Medical Tourism Pilot #1 Specification"
Cohesion: 0.40
Nodes (4): 1. Vertical Overview, 2. Representative Workflow Flow, 3. Non-Clinical Safety Guardrails, Medical Tourism Pilot #1 Specification

### Community 153 - "6. Installation & Setup"
Cohesion: 0.40
Nodes (5): 6. Installation & Setup, Step 1 — One-Time Setup, Step 2 — Daily Startup, Step 3 — Access the Application & API Testing URLs, Step 4 — Shutdown

### Community 154 - "9. Admin Control Panel"
Cohesion: 0.40
Nodes (5): 9. Admin Control Panel, Admin Controls, Handling Escalations, Starting the Dashboard, What You See

### Community 158 - "Claims-to-Evidence Traceability Matrix"
Cohesion: 0.50
Nodes (3): Claims-to-Evidence Traceability Matrix, Script and Benchmark Verification, Traceability Matrix

### Community 161 - "SMBFlow Documentation"
Cohesion: 0.50
Nodes (3): Documentation Map, Integration Providers, SMBFlow Documentation

### Community 162 - "SMBFlow Workflow Architecture & Runtime"
Cohesion: 0.50
Nodes (3): 1. Overview, 2. Dynamic Capability Resolution, SMBFlow Workflow Architecture & Runtime

### Community 163 - "11. Token & Cost Tracking"
Cohesion: 0.50
Nodes (4): 11. Token & Cost Tracking, Updating Cost Rates, What Is Tracked Per Call, Where to See It

### Community 164 - "18. JSON Schema Reference"
Cohesion: 0.50
Nodes (4): 18. JSON Schema Reference, Reasoning Agent Output (expected JSON from your prompt), Verification Agent Output, Workflow DAG (`workflows/dags/*.json`)

### Community 165 - "20. Environment Variables"
Cohesion: 0.50
Nodes (4): 20. Environment Variables, Optional, Recommended, Required

### Community 166 - "7. Configuration Guide"
Cohesion: 0.50
Nodes (4): 7.1 Client Config (`config/templates/saas.json`), 7.2 LLM Config (`config/templates/llm_config.json`), 7.3 Prompt Templates (`workflows/prompts/saas/`), 7. Configuration Guide

### Community 167 - "stop.ps1"
Cohesion: 0.83
Nodes (3): Get-PortProcess(), Stop-ProjectPortSafely(), Test-ProjectProcess()

### Community 171 - "2. How It Works"
Cohesion: 0.67
Nodes (3): 2. How It Works, The Agent Chain, What Makes It Configurable

### Community 172 - "5. Prerequisites"
Cohesion: 0.67
Nodes (3): 5. Prerequisites, API Keys (at least one LLM required), Required

## Knowledge Gaps
- **49 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `TokenData` connect `TokenData` to `ConversationIngestionRecord`, `crud.py`, `ToolConnection`, `test_meeting_intelligence_node5b.py`, `meeting_intelligence.py`, `RelationshipContact`, `export_product_launch_campaign`, `test_meeting_intelligence_daily_briefing.py`, `ai_generate_workflow`, `StateManager`, `pytest`, `test_meeting_intelligence_node5a.py`, `post`, `workflow_catalog_to_dict`, `Organization`, `BaseModel`, `WorkflowInstance`, `ApprovalItem`, `test_meeting_intelligence_node4.py`, `os`, `admin_qa.py`, `AsyncSession`, `test_product_launch.py`, `copilot.py`, `test_meeting_intelligence_modes.py`, `test_meeting_intelligence_node1.py`, `admin.py`, `Base`, `test_meeting_intelligence_node3.py`, `AutoEvalService`, `test_meeting_intelligence_contact_research.py`, `create_and_publish_custom_workflow`, `run_contact_research`, `test_meeting_intelligence_google_meet_capture.py`, `test_complete_application.py`, `get_org_with_details`, `AuditEvent`, `test_run_custom_workflow`, `execute_football_agent_os`, `approve_email_draft`, `get_current_user_from_token`, `decide_approval_item`?**
  _High betweenness centrality (0.063) - this node is a cross-community bridge._
- **Are the 258 inferred relationships involving `TokenData` (e.g. with `get_admin_user()` and `get_auth_user()`) actually correct?**
  _`TokenData` has 258 INFERRED edges - model-reasoned connections that need verification._
- **Should `TokenData` be split into smaller, more focused modules?**
  _Cohesion score 0.04192298929141034 - nodes in this community are weakly interconnected._
- **Why does `LLMRouter` connect `LLMRouter` to `TokenData`, `orchestrator.py`, `meeting_intelligence.py`, `RelationshipContact`, `json`, `test_meeting_intelligence_daily_briefing.py`, `pytest`, `post`, `WorkflowInstance`, `ApprovalItem`, `admin_qa.py`, `WorkflowOrchestrator`, `RAGEngine`, `test_product_launch.py`, `copilot.py`, `enhance_image_prompt`, `admin.py`, `AutoEvalService`, `GraphRAGEngine`, `RunCostTracker`, `.research`, `control_panel.py`, `_run_workflow_with_dashboard`, `test_run_custom_workflow`, `execute_football_agent_os`?**
  _High betweenness centrality (0.018) - this node is a cross-community bridge._
- **Should `crud.py` be split into smaller, more focused modules?**
  _Cohesion score 0.03235728346456693 - nodes in this community are weakly interconnected._
- **Why does `ToolConnection` connect `ToolConnection` to `TokenData`, `crud.py`, `test_meeting_intelligence_node5b.py`, `meeting_intelligence.py`, `json`, `test_meeting_intelligence_node5a.py`, `post`, `Organization`, `WorkflowInstance`, `admin_qa.py`, `test_product_launch.py`, `MeetMockSession`, `admin.py`, `Base`, `WorkflowSystemLogger`, `test_universal_workflow_qa_center.py`, `test_meeting_intelligence_google_meet_capture.py`, `test_production_workflow_management.py`, `test_run_custom_workflow`?**
  _High betweenness centrality (0.016) - this node is a cross-community bridge._
- **Should `ToolConnection` be split into smaller, more focused modules?**
  _Cohesion score 0.03263305322128852 - nodes in this community are weakly interconnected._