# Graph Report - 个人知识库  (2026-11-08)

## Corpus Check
- Corpus is ~20,788 words - fits in a single context window. You may not need a graph.

## Summary
- 612 nodes · 1536 edges · 32 communities (23 shown, 9 thin omitted)
- Extraction: 91% EXTRACTED · 9% INFERRED · 0% AMBIGUOUS · INFERRED: 144 edges (avg confidence: 0.94)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- Backend Admin & Data Infrastructure
- Authentication API
- AI Assistant Backend
- Assistant Frontend API
- Knowledge Backend API
- Frontend Build Tooling
- User Management Frontend API
- Knowledge Review UI
- App Shell & Bootstrap
- Backend Configuration & File Processing
- HTTP Client & Admin Frontend
- Knowledge Frontend Types & API
- Notifications & Alerts
- Knowledge CRUD UI
- Ingestion Jobs & SSE
- Frontend Dependencies & Legacy Store
- Auth Frontend Flow
- TypeScript App Config
- Registration UI
- Taxonomy Management
- Authentication Architecture Docs
- Prettier Config
- Knowledge Ingestion Client
- TypeScript Project Config
- Vue Entry Documentation
- AI & File Dependencies

## God Nodes (most connected - your core abstractions)
1. `User` - 55 edges
2. `IngestJob` - 22 edges
3. `KnowledgeItem` - 21 edges
4. `Base` - 19 edges
5. `utc_now()` - 19 edges
6. `answer_question()` - 14 edges
7. `ApiError` - 13 edges
8. `errorText()` - 13 edges
9. `Notification` - 12 edges
10. `publish()` - 12 edges

## Surprising Connections (you probably didn't know these)
- `FastAPI Async Backend Stack` --conceptually_related_to--> `Secure Authentication Design`  [INFERRED]
  backend/requirements.txt → docs/用户登录与注册全栈实现.md
- `overview()` --uses--> `User`  [INFERRED]
  backend/app/api/admin.py → backend/app/models/users.py
- `recent_jobs()` --uses--> `User`  [INFERRED]
  backend/app/api/admin.py → backend/app/models/users.py
- `_retrieve_knowledge()` --uses--> `KnowledgeItem`  [INFERRED]
  backend/app/api/assistant.py → backend/app/models/knowledge.py
- `_knowledge_context()` --uses--> `KnowledgeItem`  [INFERRED]
  backend/app/api/assistant.py → backend/app/models/knowledge.py

## Import Cycles
- 3-file cycle: `backend/app/database.py -> backend/app/models/__init__.py -> backend/app/models/assistant.py -> backend/app/database.py`
- 3-file cycle: `backend/app/database.py -> backend/app/models/__init__.py -> backend/app/models/knowledge.py -> backend/app/database.py`
- 3-file cycle: `backend/app/database.py -> backend/app/models/__init__.py -> backend/app/models/users.py -> backend/app/database.py`
- 4-file cycle: `backend/app/database.py -> backend/app/models/__init__.py -> backend/app/models/assistant.py -> backend/app/models/users.py -> backend/app/database.py`
- 4-file cycle: `backend/app/database.py -> backend/app/models/__init__.py -> backend/app/models/knowledge.py -> backend/app/models/users.py -> backend/app/database.py`

## Communities (32 total, 9 thin omitted)

### Community 0 - "Backend Admin & Data Infrastructure"
Cohesion: 0.00
Nodes (40): overview(), recent_jobs(), Base, init_db(), health(), lifespan(), QuizAttempt, IngestJob (+32 more)

### Community 1 - "Authentication API"
Cohesion: 0.00
Nodes (31): clear_auth_cookies(), login(), logout(), read_current_user(), refresh(), register(), set_auth_cookies(), credentials_error() (+23 more)

### Community 2 - "AI Assistant Backend"
Cohesion: 0.00
Nodes (46): answer_question(), _chat_messages(), _cosine(), create_session(), delete_wrong_question(), _generate_question(), get_session(), _knowledge_context() (+38 more)

### Community 3 - "Assistant Frontend API"
Cohesion: 0.00
Nodes (53): answerQuizQuestion(), createChatSession(), deleteWrongQuestion(), getChatSession(), getQuestionExplanation(), listChatSessions(), listWrongQuestions(), nextQuizQuestion() (+45 more)

### Community 4 - "Knowledge Backend API"
Cohesion: 0.00
Nodes (36): approve_job(), _category_for_user(), _cosine(), create_category(), create_type(), delete_knowledge(), get_job_detail(), get_knowledge() (+28 more)

### Community 5 - "Frontend Build Tooling"
Cohesion: 0.00
Nodes (34): devDependencies, npm-run-all2@^9.0.3, prettier@3.9.6, @tsconfig/node24@^24.0.5, @types/node@^24.13.4, typescript@~6.0.0, vite@^8.2.2, vite-plugin-vue-devtools@^8.2.1 (+26 more)

### Community 6 - "User Management Frontend API"
Cohesion: 0.00
Nodes (26): ListUsersParams, UserUpdateInput, createUser(), deleteUser(), listUsers(), updateUser(), auth, editingId (+18 more)

### Community 7 - "Knowledge Review UI"
Cohesion: 0.00
Nodes (29): activeJob, categories, categoryNames, detail, detailEdit, drafts, errorMessage, filters (+21 more)

### Community 8 - "App Shell & Bootstrap"
Cohesion: 0.00
Nodes (15): vue-router@^5.3.1, auth, router, app, router, pinia, auth, busy (+7 more)

### Community 9 - "Backend Configuration & File Processing"
Cohesion: 0.00
Nodes (8): Settings, split_text(), _windows(), extract_text(), extract_text_sync(), _read_docx(), _read_pdf(), _read_txt()

### Community 10 - "HTTP Client & Admin Frontend"
Cohesion: 0.00
Nodes (11): getAdminOverview(), listAdminJobs(), apiClient, ApiError, AUTH_ENDPOINTS_WITHOUT_RETRY, getErrorMessage(), RetryableRequestConfig, toApiError() (+3 more)

### Community 11 - "Knowledge Frontend Types & API"
Cohesion: 0.00
Nodes (13): getKnowledge(), listRelatedKnowledge(), AdminUserCreateInput, Category, IngestJob, IngestJobEvent, JobDetail, KnowledgeItem (+5 more)

### Community 12 - "Notifications & Alerts"
Cohesion: 0.00
Nodes (12): listNotifications(), markNotificationRead(), Notification, knownIds, notifications, open, openNotification(), refresh() (+4 more)

### Community 13 - "Knowledge CRUD UI"
Cohesion: 0.00
Nodes (12): approveIngestJob(), deleteKnowledge(), listKnowledge(), updateKnowledge(), applyFilters(), approveAll(), errorText(), goPage() (+4 more)

### Community 14 - "Ingestion Jobs & SSE"
Cohesion: 0.00
Nodes (12): getIngestJob(), listActiveIngestJobs(), reviseIngestDrafts(), watchIngestJob(), appendJobEvent(), closeJobSource(), handleRouteJob(), lastEventId() (+4 more)

### Community 15 - "Frontend Dependencies & Legacy Store"
Cohesion: 0.00
Nodes (8): dependencies, axios@^1.21.0, pinia@^4.0.3, vue@^3.5.42, useCounterStore, axios, pinia, vue

### Community 16 - "Auth Frontend Flow"
Cohesion: 0.00
Nodes (6): getCurrentUser(), login(), logout(), LoginInput, User, useAuthStore

### Community 17 - "TypeScript App Config"
Cohesion: 0.00
Nodes (8): compilerOptions, noUncheckedIndexedAccess, paths, tsBuildInfoFile, exclude, extends, include, @vue/tsconfig/tsconfig.dom.json

### Community 18 - "Registration UI"
Cohesion: 0.00
Nodes (6): registerUser(), busy, errorMessage, form, router, submit()

### Community 19 - "Taxonomy Management"
Cohesion: 0.00
Nodes (7): createCategory(), createKnowledgeType(), listCategories(), listKnowledgeTypes(), addCategory(), addType(), loadMeta()

### Community 20 - "Authentication Architecture Docs"
Cohesion: 0.00
Nodes (4): FastAPI Async Backend Stack, Argon2 Password Hashing, HttpOnly Cookie Authentication, Secure Authentication Design

### Community 21 - "Prettier Config"
Cohesion: 0.00
Nodes (4): printWidth, $schema, semi, singleQuote

### Community 22 - "Knowledge Ingestion Client"
Cohesion: 0.00
Nodes (3): ingestFile(), ingestText(), startIngest()

## Knowledge Gaps
- **7 isolated node(s):** `@vue/tsconfig/tsconfig.dom.json`, `Argon2 Password Hashing`, `HttpOnly Cookie Authentication`, `FastAPI Async Backend Stack`, `AI and File Processing Dependencies` (+2 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 194 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **9 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `vue` connect `Frontend Dependencies & Legacy Store` to `Assistant Frontend API`, `Frontend Build Tooling`, `User Management Frontend API`, `Knowledge Review UI`, `App Shell & Bootstrap`, `Notifications & Alerts`, `Auth Frontend Flow`, `Registration UI`?**
  _High betweenness centrality (0.052) - this node is a cross-community bridge._
- **Are the 42 inferred relationships involving `User` (e.g. with `overview()` and `recent_jobs()`) actually correct?**
  _`User` has 42 INFERRED edges - model-reasoned connections that need verification._
- **What connects `@vue/tsconfig/tsconfig.dom.json`, `Argon2 Password Hashing`, `HttpOnly Cookie Authentication` to the rest of the system?**
  _7 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Backend Admin & Data Infrastructure` be split into smaller, more focused modules?**
  _Cohesion score 0.055633473585787754 - nodes in this community are weakly interconnected._
- **Why does `User` connect `Knowledge Backend API` to `Backend Admin & Data Infrastructure`, `Authentication API`, `AI Assistant Backend`?**
  _High betweenness centrality (0.052) - this node is a cross-community bridge._
- **Are the 15 inferred relationships involving `IngestJob` (e.g. with `overview()` and `recent_jobs()`) actually correct?**
  _`IngestJob` has 15 INFERRED edges - model-reasoned connections that need verification._
- **Should `Authentication API` be split into smaller, more focused modules?**
  _Cohesion score 0.06672519754170325 - nodes in this community are weakly interconnected._