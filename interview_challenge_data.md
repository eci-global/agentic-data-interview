# Builder Interview Challenge — Data Track
**Role:** Builder 2 (Agentic Data Engineering & Context Architecture)  
**Format:** 60-minute live vibe-coding session with the interviewer  
**Tools:** Use whatever you want — Cursor, Copilot, ChatGPT, Claude. That's the point.

---

## The Scenario

Your team has a working Purchase-to-Pay (P2P) API sitting on top of a relational database. The Dev Builder shipped the API. The QA Builder is testing it. Now it's your turn.

An AI agent needs to **reason over this data** — not just query it. When a finance user asks *"Why was invoice INV-2291 flagged?"* or *"Which vendors are creating the most AP risk this quarter?"*, the agent needs to pull the right context, understand the relationships between entities, and answer with financial precision. Zero hallucinations.

Your mission: build the **Context Engine** that makes that possible.

---

## The Schema (what's in the database)

The P2P system has the following tables. Treat this as a legacy schema you're inheriting — some relationships are implicit, not enforced by FK constraints.

```sql
vendors         (id, name, payment_terms, credit_limit, category, is_active)
purchase_orders (id, vendor_id, status, created_by, created_at, notes)
po_line_items   (id, po_id, sku, description, qty_ordered, qty_received, unit_cost)
goods_receipts  (id, po_id, received_by, received_at)
receipt_lines   (id, receipt_id, sku, qty_received)
invoices        (id, vendor_id, po_id, invoice_number, amount, status, due_date)
gl_entries      (id, invoice_id, account_code, debit, credit, posted_at)
account_codes   (id, code, name, type)  -- e.g. AP Control, Expense, COGS
```

A SQLite database pre-loaded with ~500 vendors, ~2,000 POs, and ~5,000 invoices (mix of statuses including some financial anomalies) will be provided by the interviewer.

---

## Your Mission (60 min core)

### Core (must ship)

**1. Semantic Layer / Schema Agent**

Build an agent that, given only a connection string, can:
- Crawl the schema and infer the business meaning of each table and column
- Identify implicit relationships (e.g., `receipt_lines.sku` maps to `po_line_items.sku` even without a FK)
- Produce a structured `schema_context.json` that describes entities, relationships, and business purpose in natural language

This is the "undocumented schema archaeology" problem. Use an LLM to generate the semantic layer, not a human.

**2. RAG Pipeline over Transactional Data**

Build a retrieval pipeline that lets a user (or agent) ask natural language questions about the P2P data and get accurate, grounded answers:

- Embed and index a meaningful representation of the data — don't just chunk raw SQL rows. Think about what the "unit of knowledge" is for an accounts payable question.
- Use `pgvector` (if Postgres is available), `Qdrant` (local Docker), or `chromadb` (zero-infra fallback) for vector storage
- Implement hybrid search: combine semantic similarity with SQL-based filtering (e.g., restrict to a vendor or date range before semantic ranking)

Test it against these questions:
- *"Which vendors have invoices that were approved without a complete goods receipt?"*
- *"What's the total AP exposure for vendors on NET60 terms?"*
- *"Are there any invoices from the same vendor with duplicate invoice numbers?"*

**3. Data Integrity Agent**

Build a lightweight agent that scans the database and surfaces anomalies:
- Invoices approved without a matching GL entry
- POs with received qty > ordered qty
- Vendors with total invoiced amount > their credit limit
- GL entries that don't balance (debits ≠ credits per invoice)

Output: a structured anomaly report in JSON.

### Stretch Goals (if time allows)

- **Knowledge Graph**: Use `networkx` or a lightweight approach to map the entity relationships (Vendor → PO → Invoice → GLEntry) and identify which vendor has the deepest dependency chain in current open transactions
- **Synthetic Data Generator**: Build a pipeline that generates statistically realistic P2P data (preserving foreign key integrity and realistic distributions of statuses) for use in eval datasets
- **Context Window Packing**: Given a specific invoice ID, build a function that assembles the most relevant context (vendor history, PO, receipts, GL entries, related anomalies) into a single LLM-ready string that fits in a 4K token window with the highest signal-to-noise ratio

---

## What We're Watching For

- **Schema reasoning** — Can you interpret a legacy schema without documentation and produce accurate semantic labels? Do you ask good questions about ambiguous columns?
- **Retrieval strategy** — Are you thinking about what the right "unit" to embed is? (A raw row? A joined summary? A relationship description?) Do you understand precision vs. recall trade-offs for financial queries?
- **Financial domain awareness** — Do you understand what makes AP data sensitive? Do you know what a 3-way match is and why it matters?
- **Anomaly instincts** — Do you go beyond the spec and find edge cases in the data we didn't tell you to look for?
- **AI leverage** — Are you using LLMs to reason about the schema and data, or just using them to write boilerplate SQL?
- **Shipping** — A runnable pipeline and at least one working question-answering demo by the end of the session.

---

## Setup Notes

- SQLite DB with seed data will be provided (no infra required for core)
- For vector store: `chromadb` requires no infra; `qdrant` can be run via `docker run -p 6333:6333 qdrant/qdrant`
- `langchain`, `llama-index`, or raw SDK calls are all acceptable approaches

---

## Conversation Starters (we'll use these to probe during the session)

Be ready to discuss:
- Your schema agent generated a semantic layer. How do you **evaluate** whether it's accurate enough to trust for financial queries?
- When a user asks a question your RAG pipeline can't answer confidently, what should happen? How do you detect and surface low-confidence retrievals?
- ERP schemas often have 300-500 tables. How does your approach scale beyond the 8 tables here — what breaks first, and how would you fix it?
