"""Gửi nhãn thật (is_fraud) về hệ thống SAU một độ trễ, tách khỏi luồng chấm điểm.

Trong vận hành thật, nhãn chỉ có sau khi điều tra hoặc chargeback. Replay vẫn
tách nhãn khỏi payload như trước (ghi ra data/labels.csv); module này mô phỏng
việc nhãn "về trễ" bằng cách gửi chúng tới ``POST /api/v1/labels`` sau
``delay_s`` giây, để monitoring tính được recall/precision lúc chạy.

Dùng trong replay (``--label-delay-s 30``) hoặc chạy riêng sau khi replay xong:
  python -m simulator.labels --labels data/labels.csv --url http://localhost:8080
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import os
import time
from collections import deque

import httpx

LABELS_PATH = "/api/v1/labels"
BATCH_SIZE = 500


def parse_label(value) -> bool | None:
    """'1'/'0', 1.0/0.0, True/False -> bool; trống hoặc lạ -> None (bỏ qua)."""
    text = str(value).strip().lower() if value is not None else ""
    if text in {"1", "1.0", "true"}:
        return True
    if text in {"0", "0.0", "false"}:
        return False
    return None


async def post_labels(client: httpx.AsyncClient, items: list[tuple[str, bool]], source: str) -> int:
    sent = 0
    for offset in range(0, len(items), BATCH_SIZE):
        batch = items[offset:offset + BATCH_SIZE]
        resp = await client.post(LABELS_PATH, json={
            "source": source, "labels": [{"txn_id": txn, "is_fraud": label} for txn, label in batch]})
        resp.raise_for_status()
        sent += len(batch)
    return sent


class LabelFeeder:
    """Giữ nhãn trong hàng chờ và chỉ gửi khi đã đủ ``delay_s`` giây kể từ lúc giao dịch được gửi."""

    def __init__(self, client: httpx.AsyncClient, delay_s: float, source: str = "simulator",
                 poll_s: float = 0.5, clock=time.monotonic) -> None:
        self.client, self.delay_s, self.source = client, max(0.0, delay_s), source
        self.poll_s, self.clock = poll_s, clock
        self.pending: deque[tuple[float, str, bool]] = deque()
        self.sent = 0
        self.failed = 0

    def add(self, txn_id: str, value) -> None:
        label = parse_label(value)
        if txn_id and label is not None:
            self.pending.append((self.clock() + self.delay_s, str(txn_id), label))

    async def flush_due(self) -> None:
        now = self.clock()
        due = []
        while self.pending and self.pending[0][0] <= now:
            _, txn_id, label = self.pending.popleft()
            due.append((txn_id, label))
        if not due:
            return
        try:
            self.sent += await post_labels(self.client, due, self.source)
        except httpx.HTTPError:
            self.failed += len(due)          # nhãn là dữ liệu đánh giá, không chặn replay

    async def run(self, done: asyncio.Event) -> None:
        """Gửi dần cho tới khi replay báo xong và hàng chờ đã trống."""
        while not (done.is_set() and not self.pending):
            await self.flush_due()
            if self.pending or not done.is_set():
                await asyncio.sleep(self.poll_s)


def read_labels(path: str) -> list[tuple[str, bool]]:
    with open(path, newline="", encoding="utf-8") as handle:
        rows = [(row.get("txn_id"), parse_label(row.get("is_fraud"))) for row in csv.DictReader(handle)]
    return [(txn, label) for txn, label in rows if txn and label is not None]


async def send_file(url: str, path: str, source: str) -> int:
    headers = {"X-API-Key": os.getenv("SIMULATOR_API_KEY", "dev-sim-key")}
    async with httpx.AsyncClient(base_url=url, headers=headers, timeout=10.0) as client:
        return await post_labels(client, read_labels(path), source)


def main() -> None:
    ap = argparse.ArgumentParser(description="Gửi nhãn thật về hệ thống (mô phỏng nhãn về trễ)")
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--labels", default="data/labels.csv", help="file nhãn do simulator.replay ghi ra")
    ap.add_argument("--source", default="simulator")
    args = ap.parse_args()
    n = asyncio.run(send_file(args.url, args.labels, args.source))
    print(f"Đã gửi {n} nhãn từ {args.labels}")


if __name__ == "__main__":
    main()
