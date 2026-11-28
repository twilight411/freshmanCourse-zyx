"""Click through all Spider, BIRD, and BEAVER cases in Next.js and verify the backend receipts."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from playwright.async_api import async_playwright, expect

CASE_ROOT = Path(__file__).resolve().parents[1] / "cases"
CASE_COUNTS = {"spider": 3, "bird": 36, "beaver": 10}


async def check_dataset(browser, base_url, dataset):
    page = await browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    response = await page.goto(base_url + "/case-workflows", wait_until="networkidle", timeout=60000)
    assert response and response.status == 200
    await page.get_by_label("数据集").select_option(dataset)
    count = CASE_COUNTS[dataset]
    await expect(page.locator("aside ol li")).to_have_count(count)

    for number in range(1, count + 1):
        folder = CASE_ROOT / dataset / f"case{number}"
        frontend = json.loads((folder / "frontend.json").read_text(encoding="utf-8"))
        case_id = frontend["case_id"]
        path = f"/rsi-case-api/{dataset}/case{number}/run"
        await page.get_by_role("button", name=f"case{number} {case_id}", exact=True).click()
        await expect(page.get_by_role("heading", name=f"case{number} · {case_id}")).to_be_visible()
        async with page.expect_response(
            lambda reply: reply.request.method == "POST" and reply.url.endswith(path),
            timeout=90000,
        ) as pending:
            await page.get_by_role("button", name="运行此案例").click()
        response = await pending.value
        result = await response.json()
        assert response.status == 200, (case_id, response.status, result)
        assert result["case_id"] == case_id
        assert response.request.post_data_json == {"edges": frontend["edges"]}
        assert result["execution"] == "fresh_local_sql_replay"
        assert result["stages"]["N6"]["ex"] == {"baseline": False, "adjusted": True}, result
        for query in result["stages"]["N5"].values():
            assert query["status"] == "ok", (case_id, query)
        for filename, digest in result["files_sha256"].items():
            assert hashlib.sha256((folder / filename).read_bytes().replace(b"\r\n", b"\n")).hexdigest() == digest
        assert json.loads((folder / "result.json").read_text(encoding="utf-8")) == result
        await expect(page.get_by_text(result["time"], exact=True)).to_be_visible()
        await expect(page.get_by_test_id("case-ex")).to_have_text("EX 0 → 1")
        print(f"{dataset} case{number} {case_id}: HTTP 200, EX 0 → 1", flush=True)

    assert not errors, errors
    await page.close()
    print(f"{dataset}: {count}/{count}, browser errors 0", flush=True)


async def main(base_url, channel):
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel=channel, headless=True)
        await asyncio.gather(*(check_dataset(browser, base_url, name) for name in CASE_COUNTS))
        await browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:3001")
    parser.add_argument("--channel", default="msedge")
    options = parser.parse_args()
    asyncio.run(main(options.base_url.rstrip("/"), options.channel))
