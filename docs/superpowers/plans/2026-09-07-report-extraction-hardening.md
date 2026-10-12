# AI Report Extraction Hardening Implementation Plan

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make URL-based AI report initialization reliably produce Markdown content, expose extraction failures clearly, and prevent unsafe or misleading requests.

**Architecture:** Keep the existing `scrape_article()` adapter boundary and replace only its HTML-selection internals with Trafilatura. Keep the existing downloader boundary so URL validation, redirect control, response limits, and image handling remain owned by MBI. The API validates the article before AI drafting; the React page clears stale state and reflects extraction quality.

**Tech Stack:** Python 3.12+, Trafilatura 2.2.x, requests, BeautifulSoup, Starlette, React/TypeScript, pytest.

**Spec:** Approved audit design in the preceding conversation on 2026-09-07.

## Global Constraints

- Preserve the public `scrape_article()` and `ScrapedArticle` usage shape unless a defaulted diagnostic field is required.
- HTML extraction output sent to the analyzer is Markdown with absolute source links.
- URL fetching allows only `http` and `https`, rejects non-public resolved addresses, and revalidates every redirect.
- Empty or unusable extraction is an API error, never a successful empty article.
- Do not add a browser renderer or a new abstraction layer in this change.
- Add one focused regression test for every non-trivial behavior changed.

---

### Task 1: Add Trafilatura and a deterministic extraction regression

**Files:**
- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Modify: `tests/test_report_generator.py`
- Modify: `ui/_lib/report_generator/contracts.py`
- Modify: `ui/_lib/report_generator/web_scraper.py`

**Interfaces:**
- `scrape_article(url, is_url=True, cache_dir=None) -> ScrapedArticle` remains the entry point.
- `ScrapedArticle.raw_text` contains Markdown for URL input.
- `ScrapedArticle.error` is `None` for usable content and contains a user-safe diagnostic for fetch/extraction failure.

- [ ] **Step 1: Write a failing fixture-based test**

Add a test HTML fixture containing two unrelated `<article>` elements and one `.post-body` article. Mock the HTTP response and assert that `scrape_article()` returns non-empty Markdown containing the real article text and an absolute link.

- [ ] **Step 2: Run the focused test and confirm it fails**

Run:

```powershell
pytest tests/test_report_generator.py -k "scrape_article" -q
```

Expected: FAIL because the current parser selects the first unrelated `<article>`.

- [ ] **Step 3: Add the dependency and implement the smallest extraction path**

Add `trafilatura>=2.2,<3`, keep the existing downloader, call `trafilatura.extract(html, url=target_url, output_format="markdown", include_links=True, include_images=True, include_comments=False, favor_recall=True)`, and derive `paragraphs` from non-empty Markdown blocks. Use existing title extraction only as metadata fallback.

- [ ] **Step 4: Run the focused test and confirm it passes**

Run:

```powershell
pytest tests/test_report_generator.py -k "scrape_article" -q
```

Expected: PASS.

### Task 2: Harden URL fetching and failure signaling

**Files:**
- Modify: `ui/_lib/report_generator/web_scraper.py`
- Modify: `mbi_api/routes/reports.py`
- Modify: `tests/test_report_generator.py`
- Modify: `tests/api/test_mbi_api.py`

**Interfaces:**
- `_fetch_html(url: str) -> tuple[str, str]` returns final URL and bounded HTML or raises a scraper error.
- `/api/reports/scrape` returns `422` with `error` when extraction is empty or invalid.
- `/api/reports/draft` accepts URL-only input by scraping it, and returns `422` when no usable text exists.

- [ ] **Step 1: Add failing tests for empty extraction, private URL, and URL-only draft**

Assert that an HTML page with no extractable content returns `422`, `http://127.0.0.1` is rejected before fetching, and `/api/reports/draft` with a valid mocked URL reaches the adapter with extracted Markdown.

- [ ] **Step 2: Run those tests and confirm failure**

Run:

```powershell
pytest tests/api/test_mbi_api.py -k "reports" -q
```

Expected: FAIL because empty scrape currently returns `200` and draft does not fetch URL input.

- [ ] **Step 3: Implement bounded, redirect-aware fetching**

Validate the URL scheme and hostname, resolve the hostname and reject loopback/private/link-local/multicast/unspecified addresses, fetch with `stream=True` and `allow_redirects=False`, cap the response body, permit only HTML content types, and repeat validation for each redirect up to five hops. Run the synchronous scraper through `asyncio.to_thread()` in the async routes.

- [ ] **Step 4: Make API failure states explicit**

Return `422` for empty extraction, preserve a safe error message, and make draft use supplied text first or scrape the URL when text is absent. Do not send an empty `ScrapedArticle` to an analyzer.

- [ ] **Step 5: Run the focused API tests**

Run:

```powershell
pytest tests/api/test_mbi_api.py -k "reports" -q
```

Expected: PASS.

### Task 3: Prevent stale and misleading UI state

**Files:**
- Modify: `ui/frontend/src/pages/ReportGeneratorPage.tsx`
- Modify: `ui/frontend/src/api.ts`

**Interfaces:**
- `handleScrape()` clears previous URL-derived content before a new URL request.
- The page reports extraction failure when `raw_text.trim()` is empty and disables drafting until usable content exists.

- [ ] **Step 1: Add the smallest UI regression check available in the existing frontend setup**

If no component test runner exists, keep this behavior covered through the API contract test and TypeScript build; do not add a new test framework.

- [ ] **Step 2: Implement state handling**

Clear `scrapedData` and stale URL-derived text when a new URL scrape begins, pass either URL or text explicitly, show extracted character count, and set an error status instead of success for an empty response.

- [ ] **Step 3: Build the frontend**

Run:

```powershell
Set-Location ui/frontend
npm run build
```

Expected: exit code 0.

### Task 4: Validate AI input/output without hiding failures

**Files:**
- Modify: `ui/_lib/report_generator/ai_adapters.py`
- Modify: `mbi_api/routes/reports.py`
- Modify: `tests/test_report_generator.py`

**Interfaces:**
- Codex receives only non-empty Markdown source content.
- Parsed Codex output must be an object with the required top-level fields for its report type.
- Codex execution or invalid structured output is logged and reported distinctly from the intentional local fallback used when the binary is unavailable.

- [ ] **Step 1: Add tests for empty input and invalid structured output**

Assert that an empty article is rejected before adapter execution and an invalid Codex object does not become a fabricated report.

- [ ] **Step 2: Implement validation and diagnostics**

Use the already-installed `jsonschema` dependency or a small required-field validator; retain fallback only for unavailable Codex, and log the reason when fallback is selected.

- [ ] **Step 3: Run focused report-generator tests**

Run:

```powershell
pytest tests/test_report_generator.py -q
```

Expected: PASS.

### Task 5: Repository verification and deployment gate

**Files:**
- No new production files.

- [ ] **Step 1: Run lint/type/build checks relevant to changed code**

```powershell
ruff check ui/_lib/report_generator mbi_api tests
Set-Location ui/frontend
npm run build
```

- [ ] **Step 2: Run the focused and full test suites**

```powershell
Set-Location D:/MTI/worktrees/profile-workspace-parity
pytest tests/test_report_generator.py tests/api/test_mbi_api.py -q
pytest -q
```

- [ ] **Step 3: Review GitNexus impact and detect changes**

Run the impact query for `scrape_article` and `draft_report`, then:

```powershell
gitnexus detect-changes --scope all --repo MTI
```

Investigate any HIGH, CRITICAL, or UNKNOWN result before commit.

- [ ] **Step 4: Smoke-test the known failing URL**

POST the The Hacker News URL to `/api/reports/scrape` and assert a non-empty Markdown response with a positive paragraph count.

- [ ] **Step 5: Commit and deploy only after all gates pass**

```powershell
git add pyproject.toml uv.lock ui/_lib/report_generator mbi_api/routes/reports.py ui/frontend/src tests
git commit -m "fix: harden AI report source extraction"
git push production HEAD:master
```
