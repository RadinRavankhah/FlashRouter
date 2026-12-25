"""Seed a throwaway FlashRouter instance with demo data (README screenshots).

Start the gateway on a scratch data dir and the mock upstream first:

    FLASHROUTER_DATA_DIR=.demo-data flashrouter run --port 20196
    python scripts/demo_upstream.py --port 20197
    python scripts/demo_seed.py

Creates four providers, five accounts, models via Discover, three combos and
three API keys; sends 90 chat completions through the gateway; spreads 60 of
them over the previous nine days; then leaves the Models page ready for a
"Refresh prices" preview (one stale imported price, one manually-set price).

The database is ``.demo-data/flashrouter.db`` under the repo root by default —
keep the demo data dir gitignored and never point this at your real data.
"""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
import time
from pathlib import Path

import httpx

PROVIDERS = [
    ("OpenRouter", "openrouter"),
    ("DeepSeek", "deepseek"),
    ("Groq", "groq"),
    ("z.ai", "zai"),
]

PROMPTS = [
    "Refactor the request logger so cache write tokens are recorded per attempt.",
    "Why does the SSE proxy buffer until the whole response arrives? Find the bug.",
    "Add a test for the combo fallback when the first provider returns 429.",
    "Summarize what changed in the last commit and list the risky parts.",
    "Write a migration that adds price_source to the models table.",
    "Explain how the streaming usage normalization handles Anthropic events.",
    "Profile the /v1/chat/completions path and suggest two quick wins.",
    "Fix the failing test in tests/integration/test_combos.py.",
]

SYSTEM_PROMPT = (
    "You are a coding agent working inside the FlashRouter repository on the user's laptop. "
    "You can read and edit files, run tests, and inspect git history. Prefer small, focused "
    "changes; keep the existing architecture and naming conventions; run the test suite after "
    "edits. This repository is a local-first LLM router: a FastAPI gateway in src/flashrouter, "
    "a React dashboard built into ui/dist, and SQLite storage. Before making a change, inspect "
    "the relevant module and its tests. When you run tools, summarize the output briefly. "
) * 18


def wait_for_gateway(client: httpx.Client, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if client.get("/healthz").status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise SystemExit(f"gateway not reachable at {client.base_url}")


def seed(base_url: str, upstream_url: str, db_path: Path) -> None:
    client = httpx.Client(base_url=base_url, timeout=30.0)
    wait_for_gateway(client)
    rng = random.Random(7)

    def post(path: str, body: dict | None = None) -> dict:
        response = client.post(path, json=body if body is not None else {})
        response.raise_for_status()
        return response.json()

    provider_ids: dict[str, int] = {}
    for name, slug in PROVIDERS:
        created = post("/admin/api/providers", {
            "name": name,
            "base_url": f"{upstream_url}/{slug}/v1",
        })
        provider_ids[slug] = created["id"]
        post(f"/admin/api/providers/{created['id']}/accounts", {
            "name": "primary",
            "secret": f"sk-{slug}-demo-1",
        })
        if slug == "openrouter":
            post(f"/admin/api/providers/{created['id']}/accounts", {
                "name": "backup",
                "priority": 50,
                "secret": "sk-openrouter-demo-2",
            })
        result = post(f"/admin/api/providers/{created['id']}/discover")
        print("discover", slug, result.get("imported"), result.get("priced"))

    def combo(name: str, description: str, targets: list[tuple[str, str]]) -> None:
        post("/admin/api/combos", {
            "name": name,
            "description": description,
            "targets": [
                {"provider_id": provider_ids[slug], "model": model}
                for slug, model in targets
            ],
        })

    combo("coding-fast", "DeepSeek Flash with an OpenRouter fallback", [
        ("deepseek", "deepseek-v4.1-flash"),
        ("openrouter", "deepseek/deepseek-v4.1-flash"),
    ])
    combo("coding-smart", "Claude Sonnet via OpenRouter, falling back to DeepSeek Pro", [
        ("openrouter", "anthropic/claude-sonnet-4.6"),
        ("deepseek", "deepseek-v4.1-pro"),
    ])
    combo("coding-cheap", "Groq first (rate limits often), DeepSeek fallback", [
        ("groq", "llama-4.1-70b"),
        ("deepseek", "deepseek-v4.1-flash"),
    ])

    key_cc = post("/admin/api/keys", {
        "name": "claude-code",
        "allowed_combos": ["coding-fast", "coding-smart"],
    })
    key_cursor = post("/admin/api/keys", {"name": "cursor", "allowed_combos": []})
    key_bot = post("/admin/api/keys", {"name": "telegram-bot", "allowed_combos": []})
    print("keys", [key["name"] for key in (key_cc, key_cursor, key_bot)])

    def chat(combo_name: str, token: str, stream: bool = False) -> httpx.Response:
        return client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "model": combo_name,
                "stream": stream,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT.strip()},
                    {"role": "user", "content": rng.choice(PROMPTS)},
                ],
            },
        )

    for index in range(90):
        combo_name = rng.choices(
            ["coding-fast", "coding-smart", "coding-cheap"], weights=[5, 3, 2]
        )[0]
        if combo_name == "coding-cheap" or rng.random() < 0.75:
            token = key_cursor["token"]
        elif rng.random() < 0.75:
            token = key_cc["token"]
        else:
            token = key_bot["token"]
        response = chat(combo_name, token, stream=index % 6 == 0)
        if response.status_code != 200:
            print("chat", index, combo_name, response.status_code, response.text[:120])
        time.sleep(0.01)

    # Refresh-prices preview state: one imported price goes stale, one is manual.
    models = client.get("/admin/api/models").json()
    manual = next(model for model in models if model["model"] == "deepseek-v4.1-pro")
    client.put(f"/admin/api/models/{manual['id']}", json={
        "price_in": 0.50, "price_out": 2.00, "price_cache_in": None,
    })
    con = sqlite3.connect(db_path)
    con.execute(
        "UPDATE models SET price_in=0.25, price_out=1.10 WHERE model='qwen/qwen3.5-coder'"
    )

    # Spread 60 requests over the previous nine days so the Overview chart is filled.
    ids = [row[0] for row in con.execute("SELECT id FROM requests ORDER BY id")]
    for index, request_id in enumerate(ids[:-30]):
        delta = f"-{1 + (index % 9)} days"
        rid = con.execute(
            "SELECT request_id FROM requests WHERE id = ?", (request_id,)
        ).fetchone()[0]
        con.execute(
            "UPDATE requests SET created_at = datetime(created_at, ?), "
            "finished_at = datetime(finished_at, ?) WHERE id = ?",
            (delta, delta, request_id),
        )
        con.execute(
            "UPDATE request_attempts SET started_at = datetime(started_at, ?), "
            "finished_at = datetime(finished_at, ?) WHERE request_id = ?",
            (delta, delta, rid),
        )
        con.execute(
            "UPDATE usage_records SET created_at = datetime(created_at, ?) "
            "WHERE request_id = ?",
            (delta, rid),
        )
        con.execute(
            "UPDATE payloads SET created_at = datetime(created_at, ?) WHERE request_id = ?",
            (delta, rid),
        )
    con.commit()
    print("requests:", con.execute("SELECT COUNT(*) FROM requests").fetchone()[0])
    print("statuses:", con.execute(
        "SELECT status, COUNT(*) FROM requests GROUP BY status"
    ).fetchall())
    print("today:", con.execute(
        "SELECT COUNT(*), ROUND(SUM(cost), 4) FROM requests "
        "WHERE date(created_at) = date('now')"
    ).fetchone())
    print("payloads:", con.execute("SELECT COUNT(*) FROM payloads").fetchone()[0])
    con.close()
    client.close()


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Seed a demo FlashRouter instance")
    parser.add_argument("--base-url", default="http://127.0.0.1:20196")
    parser.add_argument("--upstream-url", default="http://127.0.0.1:20197")
    parser.add_argument("--db", default=str(repo_root / ".demo-data" / "flashrouter.db"))
    args = parser.parse_args()
    db_path = Path(args.db)
    if not db_path.is_file():
        raise SystemExit(f"demo database not found at {db_path}; start the demo gateway first")
    print(json.dumps({"base_url": args.base_url, "upstream": args.upstream_url}))
    seed(args.base_url, args.upstream_url, db_path)
    print("demo seed complete")


if __name__ == "__main__":
    sys.exit(main())
