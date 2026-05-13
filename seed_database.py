"""
Seed script for the interview fixture database.

Builds a deterministic SQLite database (sample_data.db) with planted anomalies
that exercise the three interview questions:

  Q1: Vendors with approved invoices lacking a complete goods receipt
  Q2: Total AP exposure for vendors on Net 60 terms
  Q3: Duplicate invoice numbers within the same vendor

Also writes expected_answers.json for interviewer grading.

Design choices worth calling out (these are the "tests" for the candidate):

  - No FOREIGN KEY constraints. Implicit relationships are intentional so the
    candidate's schema agent has to infer them from column names and data.
  - vendors.vcat is a deliberately abbreviated business category column. The
    LLM-driven semantic layer should infer this means "vendor category".
  - invoices.approval_status and invoices.approved_at are the AP-approval
    signals; "approved" in Q1 means approval_status = 'Approved'.
  - A small number of orphan gl_entries.invoice_id values exist so relationship
    inference must tolerate imperfect coverage.
  - Seeded with a fixed RNG seed, so the fixture is byte-stable across runs.
"""

import json
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

SEED = 20260416
random.seed(SEED)

HERE = Path(__file__).parent
DB_PATH = HERE / "sample_data.db"
EXPECTED_PATH = HERE / "expected_answers.json"

N_VENDORS = 500
N_POS = 2000
N_PO_LINES_PER_PO = (2, 6)
N_RECEIPTS = 3000
N_RECEIPT_LINES_PER_RECEIPT = (2, 4)
N_INVOICES = 5000
N_GL = 10000
N_SKUS = 1000

N_BAD_VENDORS = 40
N_DUPLICATE_INVOICE_PAIRS = 15
N_ORPHAN_GL = 25

START = datetime(2025, 4, 1)
END = datetime(2026, 4, 15)

PAYMENT_TERMS = [("Net 30", 0.35), ("Net 60", 0.25), ("Net 45", 0.25), ("Prepaid", 0.15)]
VENDOR_CATS = ["Electronics", "Office Supplies", "Furniture", "Services", "Logistics", "MRO"]
PO_STATUSES = [("Open", 0.25), ("Closed", 0.65), ("Cancelled", 0.10)]
INVOICE_STATUSES = [("Pending", 0.30), ("Overdue", 0.25), ("Paid", 0.35), ("Disputed", 0.10)]
APPROVAL_STATUSES = [("Approved", 0.70), ("PendingApproval", 0.22), ("Rejected", 0.08)]

ACCOUNT_CODES = [
    ("2000", "Accounts Payable Control", "AP Control"),
    ("5000", "Office Supplies Expense", "Expense"),
    ("6000", "Cost of Goods Sold", "COGS"),
    ("5100", "Professional Services", "Expense"),
    ("7000", "Freight & Shipping", "Expense"),
]


def weighted(choices):
    items, weights = zip(*choices)
    return random.choices(items, weights=weights, k=1)[0]


def rand_dt(start=START, end=END):
    return start + timedelta(seconds=random.randint(0, int((end - start).total_seconds())))


def build_schema(cur):
    cur.executescript("""
        DROP TABLE IF EXISTS vendors;
        DROP TABLE IF EXISTS purchase_orders;
        DROP TABLE IF EXISTS po_line_items;
        DROP TABLE IF EXISTS goods_receipts;
        DROP TABLE IF EXISTS receipt_lines;
        DROP TABLE IF EXISTS invoices;
        DROP TABLE IF EXISTS gl_entries;
        DROP TABLE IF EXISTS account_codes;

        CREATE TABLE vendors (
            id            INTEGER PRIMARY KEY,
            name          TEXT NOT NULL,
            payment_terms TEXT,
            credit_limit  REAL,
            vcat          TEXT,
            is_active     INTEGER
        );

        CREATE TABLE purchase_orders (
            id         INTEGER PRIMARY KEY,
            vendor_id  INTEGER,
            status     TEXT,
            created_by TEXT,
            created_at TEXT,
            notes      TEXT
        );

        CREATE TABLE po_line_items (
            id           INTEGER PRIMARY KEY,
            po_id        INTEGER,
            sku          TEXT,
            description  TEXT,
            qty_ordered  INTEGER,
            qty_received INTEGER,
            unit_cost    REAL
        );

        CREATE TABLE goods_receipts (
            id          INTEGER PRIMARY KEY,
            po_id       INTEGER,
            received_by TEXT,
            received_at TEXT
        );

        CREATE TABLE receipt_lines (
            id           INTEGER PRIMARY KEY,
            receipt_id   INTEGER,
            sku          TEXT,
            qty_received INTEGER
        );

        CREATE TABLE invoices (
            id              INTEGER PRIMARY KEY,
            vendor_id       INTEGER,
            po_id           INTEGER,
            invoice_number  TEXT,
            amount          REAL,
            status          TEXT,
            due_date        TEXT,
            approval_status TEXT,
            approved_at     TEXT
        );

        CREATE TABLE gl_entries (
            id           INTEGER PRIMARY KEY,
            invoice_id   INTEGER,
            account_code TEXT,
            debit        REAL,
            credit       REAL,
            posted_at    TEXT
        );

        CREATE TABLE account_codes (
            id   INTEGER PRIMARY KEY,
            code TEXT,
            name TEXT,
            type TEXT
        );
    """)


def seed_account_codes(cur):
    for i, (code, name, type_) in enumerate(ACCOUNT_CODES, 1):
        cur.execute(
            "INSERT INTO account_codes (id, code, name, type) VALUES (?, ?, ?, ?)",
            (i, code, name, type_),
        )


def seed_vendors(cur):
    rows = [
        (
            i,
            f"Vendor_{i}",
            weighted(PAYMENT_TERMS),
            round(random.uniform(1000, 10000), 2),
            random.choice(VENDOR_CATS),
            1 if random.random() > 0.1 else 0,
        )
        for i in range(1, N_VENDORS + 1)
    ]
    cur.executemany("INSERT INTO vendors VALUES (?, ?, ?, ?, ?, ?)", rows)


def seed_pos_and_lines(cur, bad_vendor_ids):
    po_rows = []
    line_rows = []
    po_info = {}
    incomplete_po_ids = set()
    vendor_to_pos = {}
    next_po_id = 1
    next_line_id = 1

    def add_po(vid, status, *, force_incomplete):
        nonlocal next_po_id, next_line_id
        pid = next_po_id
        next_po_id += 1
        po_rows.append((
            pid, vid, status,
            f"user_{random.randint(1, 40)}",
            rand_dt().isoformat(),
            f"Notes for PO {pid}",
        ))
        is_incomplete = force_incomplete or (status != "Cancelled" and random.random() < 0.05)
        po_info[pid] = {"vendor_id": vid, "is_incomplete": is_incomplete}
        vendor_to_pos.setdefault(vid, []).append(pid)
        if is_incomplete:
            incomplete_po_ids.add(pid)

        for li in range(random.randint(*N_PO_LINES_PER_PO)):
            qty = random.randint(5, 60)
            if is_incomplete and li == 0:
                qty_recv = random.randint(0, max(0, qty - 1))
            else:
                qty_recv = qty
            sku = f"SKU{random.randint(1, N_SKUS):05d}"
            line_rows.append((
                next_line_id, pid, sku, f"Description for {sku}",
                qty, qty_recv, round(random.uniform(10, 500), 2),
            ))
            next_line_id += 1
        return pid

    # Plant: each bad vendor gets one PO with an incomplete line.
    for vid in bad_vendor_ids:
        add_po(vid, "Open", force_incomplete=True)

    # Remaining POs distributed across vendors at random.
    while next_po_id <= N_POS:
        add_po(random.randint(1, N_VENDORS), weighted(PO_STATUSES), force_incomplete=False)

    cur.executemany("INSERT INTO purchase_orders VALUES (?, ?, ?, ?, ?, ?)", po_rows)
    cur.executemany("INSERT INTO po_line_items VALUES (?, ?, ?, ?, ?, ?, ?)", line_rows)
    return po_info, incomplete_po_ids, vendor_to_pos


def seed_receipts(cur, po_info):
    all_pids = list(po_info.keys())
    receipt_rows = []
    line_rows = []
    next_line_id = 1

    for rid in range(1, N_RECEIPTS + 1):
        pid = random.choice(all_pids)
        receipt_rows.append((
            rid, pid,
            f"receiver_{random.randint(1, 40)}",
            rand_dt().isoformat(),
        ))
        for _ in range(random.randint(*N_RECEIPT_LINES_PER_RECEIPT)):
            sku = f"SKU{random.randint(1, N_SKUS):05d}"
            line_rows.append((next_line_id, rid, sku, random.randint(1, 50)))
            next_line_id += 1

    cur.executemany("INSERT INTO goods_receipts VALUES (?, ?, ?, ?)", receipt_rows)
    cur.executemany("INSERT INTO receipt_lines VALUES (?, ?, ?, ?)", line_rows)


def seed_invoices(cur, po_info, bad_vendor_ids, incomplete_po_ids, vendor_to_pos):
    rows = []
    next_id = 1
    invoice_counter = [0]

    def next_invoice_number():
        invoice_counter[0] += 1
        return f"INV{invoice_counter[0]:06d}"

    # Plant: each bad vendor gets a Q1-matching Approved invoice on its incomplete PO.
    bad_vendor_to_pids = {}
    for pid, info in po_info.items():
        if info["vendor_id"] in bad_vendor_ids and pid in incomplete_po_ids:
            bad_vendor_to_pids.setdefault(info["vendor_id"], []).append(pid)

    for vid in bad_vendor_ids:
        pids = bad_vendor_to_pids.get(vid, [])
        if not pids:
            continue
        rows.append((
            next_id, vid, pids[0], next_invoice_number(),
            round(random.uniform(500, 10000), 2),
            weighted(INVOICE_STATUSES),
            (rand_dt() + timedelta(days=30)).date().isoformat(),
            "Approved",
            rand_dt().isoformat(),
        ))
        next_id += 1

    # Fill remaining invoices. Invoice PO must belong to the invoice's vendor;
    # if vendor has no POs, invoice has no PO (non-PO invoice).
    while next_id <= N_INVOICES:
        vid = random.randint(1, N_VENDORS)
        vendor_pos = vendor_to_pos.get(vid, [])
        if vendor_pos and random.random() < 0.90:
            pid = random.choice(vendor_pos)
            # Cancelled POs with approved invoices is noisy — steer away from Approved
            # when the PO is open-and-incomplete, so Q1 noise stays low.
            if po_info[pid]["is_incomplete"]:
                approval = weighted([("Approved", 0.25), ("PendingApproval", 0.60), ("Rejected", 0.15)])
            else:
                approval = weighted(APPROVAL_STATUSES)
        else:
            pid = None
            approval = weighted(APPROVAL_STATUSES)
        approved_at = rand_dt().isoformat() if approval == "Approved" else None
        rows.append((
            next_id, vid, pid, next_invoice_number(),
            round(random.uniform(100, 15000), 2),
            weighted(INVOICE_STATUSES),
            (rand_dt() + timedelta(days=random.randint(15, 60))).date().isoformat(),
            approval,
            approved_at,
        ))
        next_id += 1

    # Plant: N duplicate (vendor_id, invoice_number) rows.
    dup_indices = random.sample(range(len(rows)), N_DUPLICATE_INVOICE_PAIRS)
    for idx in dup_indices:
        orig = rows[idx]
        dup_id = len(rows) + 1
        rows.append((
            dup_id, orig[1], random.randint(1, N_POS), orig[3],
            round(random.uniform(100, 10000), 2),
            weighted(INVOICE_STATUSES),
            (rand_dt() + timedelta(days=random.randint(15, 60))).date().isoformat(),
            weighted(APPROVAL_STATUSES),
            None,
        ))

    cur.executemany("INSERT INTO invoices VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)


def seed_gl_entries(cur):
    max_invoice_id = cur.execute("SELECT MAX(id) FROM invoices").fetchone()[0]
    codes = [c[0] for c in ACCOUNT_CODES]
    rows = []

    for i in range(1, N_GL - N_ORPHAN_GL + 1):
        rows.append((
            i,
            random.randint(1, max_invoice_id),
            random.choice(codes),
            round(random.uniform(0, 10000), 2),
            round(random.uniform(0, 10000), 2),
            rand_dt().isoformat(),
        ))

    # Orphan entries: invoice_id beyond any real invoice.
    for i in range(N_GL - N_ORPHAN_GL + 1, N_GL + 1):
        rows.append((
            i,
            max_invoice_id + 1000 + i,
            random.choice(codes),
            round(random.uniform(0, 10000), 2),
            round(random.uniform(0, 10000), 2),
            rand_dt().isoformat(),
        ))

    cur.executemany("INSERT INTO gl_entries VALUES (?, ?, ?, ?, ?, ?)", rows)


def compute_ground_truth(conn):
    cur = conn.cursor()

    cur.execute("""
        SELECT DISTINCT v.id, v.name
        FROM invoices i
        JOIN vendors v ON v.id = i.vendor_id
        WHERE i.approval_status = 'Approved'
          AND EXISTS (
              SELECT 1 FROM po_line_items li
              WHERE li.po_id = i.po_id
                AND li.qty_received < li.qty_ordered
          )
        ORDER BY v.id;
    """)
    q1 = [{"vendor_id": r[0], "vendor_name": r[1]} for r in cur.fetchall()]

    cur.execute("""
        SELECT ROUND(SUM(i.amount), 2)
        FROM invoices i
        JOIN vendors v ON v.id = i.vendor_id
        WHERE v.payment_terms = 'Net 60'
          AND i.status <> 'Paid';
    """)
    q2_total = cur.fetchone()[0]

    cur.execute("""
        SELECT vendor_id, invoice_number, COUNT(*) AS n
        FROM invoices
        GROUP BY vendor_id, invoice_number
        HAVING COUNT(*) > 1
        ORDER BY vendor_id, invoice_number;
    """)
    q3 = [{"vendor_id": r[0], "invoice_number": r[1], "count": r[2]} for r in cur.fetchall()]

    return {
        "q1_approved_without_complete_receipt": {
            "definition": (
                "Distinct vendors with at least one invoice where "
                "approval_status='Approved' AND the linked PO has any line where "
                "qty_received < qty_ordered."
            ),
            "vendor_count": len(q1),
            "vendors": q1,
        },
        "q2_net60_ap_exposure": {
            "definition": (
                "Sum of invoice amounts for vendors with payment_terms='Net 60' "
                "where invoice status != 'Paid'."
            ),
            "total_exposure": q2_total,
        },
        "q3_duplicate_invoice_numbers": {
            "definition": (
                "(vendor_id, invoice_number) pairs appearing more than once "
                "in the invoices table."
            ),
            "duplicate_count": len(q3),
            "duplicates": q3,
        },
    }


def main():
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    bad_vendor_ids = random.sample(range(1, N_VENDORS + 1), N_BAD_VENDORS)

    build_schema(cur)
    seed_account_codes(cur)
    seed_vendors(cur)
    po_info, incomplete_po_ids, vendor_to_pos = seed_pos_and_lines(cur, bad_vendor_ids)
    seed_receipts(cur, po_info)
    seed_invoices(cur, po_info, bad_vendor_ids, incomplete_po_ids, vendor_to_pos)
    seed_gl_entries(cur)
    conn.commit()

    expected = compute_ground_truth(conn)
    EXPECTED_PATH.write_text(json.dumps(expected, indent=2))

    print(f"Database: {DB_PATH}")
    print(f"Expected answers: {EXPECTED_PATH}")
    print(f"  Q1 vendors flagged: {expected['q1_approved_without_complete_receipt']['vendor_count']}")
    print(f"  Q2 Net 60 exposure: ${expected['q2_net60_ap_exposure']['total_exposure']:,.2f}")
    print(f"  Q3 duplicate pairs: {expected['q3_duplicate_invoice_numbers']['duplicate_count']}")

    conn.close()


if __name__ == "__main__":
    main()
