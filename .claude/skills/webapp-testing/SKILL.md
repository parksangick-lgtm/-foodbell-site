---
name: webapp-testing
description: Toolkit for interacting with and testing local web applications using Playwright. Supports verifying frontend functionality, debugging UI behavior, capturing browser screenshots, and viewing browser logs.
license: Complete terms in LICENSE.txt
---

# Web Application Testing

To test local web applications, write native Python Playwright scripts.

**Helper Scripts Available**:
- `scripts/with_server.py` - Manages server lifecycle (supports multiple servers)

**Always run scripts with `--help` first** to see usage. DO NOT read the source until you try running the script first and find that a customized solution is abslutely necessary. These scripts can be very large and thus pollute your context window. They exist to be called directly as black-box scripts rather than ingested into your context window.

## Decision Tree: Choosing Your Approach

```
First: does the page need an object the host injects (e.g. window.claude)?
    Yes → Read references/host-injected-runtime.md, then continue below.

User task → Is it static HTML?
    ├─ Yes → Read HTML file directly to identify selectors
    │         ├─ Success → Write Playwright script using selectors
    │         └─ Fails/Incomplete → Treat as dynamic (below)
    │
    └─ No (dynamic webapp) → Is the server already running?
        ├─ No → Run: python scripts/with_server.py --help
        │        Then use the helper + write simplified Playwright script
        │
        └─ Yes → Reconnaissance-then-action:
            1. Navigate and wait for networkidle
            2. Take screenshot or inspect DOM
            3. Identify selectors from rendered state
            4. Execute actions with discovered selectors
```

## Example: Using with_server.py

To start a server, run `--help` first, then use the helper:

**Single server:**
```bash
python scripts/with_server.py --server "npm run dev" --port 5173 -- python your_automation.py
```

**Multiple servers (e.g., backend + frontend):**
```bash
python scripts/with_server.py \
  --server "cd backend && python server.py" --port 3000 \
  --server "cd frontend && npm run dev" --port 5173 \
  -- python your_automation.py
```

To create an automation script, include only Playwright logic (servers are managed automatically):
```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True) # Always launch chromium in headless mode
    page = browser.new_page()
    page.goto('http://localhost:5173') # Server already running and ready
    page.wait_for_load_state('networkidle') # wait for JS to finish before reading the page
    # ... your automation logic
    browser.close()
```

## Reconnaissance-Then-Action Pattern

1. **Inspect rendered DOM**:
   ```python
   page.screenshot(path='/tmp/inspect.png', full_page=True)
   content = page.content()
   page.locator('button').all()
   ```

2. **Identify selectors** from inspection results

3. **Execute actions** using discovered selectors

## Common Pitfall

❌ **Don't** inspect the DOM before waiting for `networkidle` on dynamic apps
✅ **Do** wait for `page.wait_for_load_state('networkidle')` before inspection

⚠ **When the app sets its own ready signal** (a data attribute, a status text), navigate with `page.goto(url, wait_until='domcontentloaded')` and let the wait for that signal carry the timeout. `load` and `networkidle` also wait for third-party scripts and fonts the app does not need, so a slow CDN fails whichever test happens to navigate at that moment.

## Best Practices

- **Use bundled scripts as black boxes** - To accomplish a task, consider whether one of the scripts available in `scripts/` can help. These scripts handle common, complex workflows reliably without cluttering the context window. Use `--help` to see usage, then invoke directly. 
- Use `sync_playwright()` for synchronous scripts
- Always close the browser when done
- Use descriptive selectors: `text=`, `role=`, CSS selectors, or IDs
- Add appropriate waits: `page.wait_for_selector()` or `page.wait_for_timeout()`
- Helpers that take a selector string pass it to Playwright (`page.locator(sel)`), never to `document.querySelector` inside `evaluate`: Playwright-only syntax (`:text-is`, `:has-text`, `>>`) throws there. To run JS on the element, use `page.locator(sel).first.evaluate(fn)`. The same trap hides in a `wait_for_function` body that receives the selector as `arg` — to wait on an element, use `page.locator(sel).wait_for()`. A rule like this recurs in shapes its wording does not name, so once it has been broken twice, add a test that greps the test files for `querySelector(` fed from a variable.
- Narrow a pytest run by file, or by a parameter id that cannot occur in the path (`-k "staff-pay"`, without brackets — `-k "[staff-pay]"` selects nothing), never by a word from the folder names: `-k` matches substrings of every parent node's name, directories included, so a folder word selects everything and its negation selects nothing. Check the scope with `--collect-only -q | tail -1` before trusting a pass. Do not run several Playwright suites at once on one machine — a timeout under self-inflicted load is not a finding until it reproduces alone.
- After an async operation, a negative DOM assertion waits for that operation's own completion signal (a button label coming back, a status attribute), not for a hook that fires midway: `is_hidden()` is false for an element parked off-screen (`left:-9999px`), because it still has a box.
- After changing a helper shared by many page tests, rerun the whole test file, not a `-k` subset: the subset never runs the other callers.
- A test that fails only under full-suite load is a timing defect until shown otherwise. Rerun it with a much longer wait: a value that never arrives was lost, not late. Reproduce with CDP `Emulation.setCPUThrottlingRate` (rate 6, Chromium) — `page.context.new_cdp_session(page).send('Emulation.setCPUThrottlingRate', {'rate': 6})` — and keep the throttle in the regression test after the fix.
- Before treating a timeout that reproduces on one machine only as the app's, read the waiting side at the moment of the timeout: `document.readyState`, the parsed length (`document.documentElement.outerHTML.length`) against the file size, `performance.getEntriesByType('navigation')`, and the requests that started but never finished or failed (`page.on('request' / 'requestfinished' / 'requestfailed')`). A truncated document or a `net::ERR_*` on the document request points at the serving layer (the harness's own HTTP server, a proxy, antivirus), not the page. When a harness change seems to fix it, A/B it against the original in alternating tries within one run (odd tries original, even tries variant): a clean run on its own proves nothing, because intermittent failures also vanish by themselves. Then reproduce the serving-layer failure without the browser (a plain `http.client` loop) — many more tries per minute, and one suspect fewer.
- To inject a failure into a third-party ES module loaded from a CDN (e.g. one SDK call the test backend's rules cannot make fail), fulfil the module's URL with a small wrapper: `import * as real from '<url>?real'; export * from '<url>?real';` plus local exports of only the functions to override — a local export shadows the same name from `export *`, so everything else stays the real module. Add `Access-Control-Allow-Origin: *` to the fulfilled response (a cross-origin module script needs CORS), exclude the `?real` URL from the route predicate (a lambda on the URL, not a glob), and open that test's context with `service_workers='block'` when the app registers a service worker (`page.route` never sees requests a service worker answers — `references/offline-and-service-worker.md`). Have the wrapper set a marker (e.g. `window.__shim`) when it fires and wait for it before asserting, so a result is never about a wrapper that silently did not load; keep a no-error case in the same parametrization as the contrast.
- To bind a loop variable into a `page.route` handler, use `functools.partial(serve, src=src)` with `def serve(route, *, src)`, or a factory that returns a closure — never a positional default (`lambda r, src=src: ...`). The Python API counts the handler's positional parameters and passes `(route, request)` to fill them, so the request silently replaces the default and every route fulfils with `<Request url=...>` instead of the file (checked on Playwright 1.62). Read one fulfilled body back before trusting a comparison built on the routes.
- To prove a web font was applied (before a screenshot or a generated image), wait for `document.fonts.ready`, then require a loaded face — `[...document.fonts].some(f => f.family.includes(name) && f.status === 'loaded')` — or compare a test string's rendered width with the fallback font's. Never use `document.fonts.check()` as proof: it answers true for a family that does not exist (no faces, so nothing left to load). Keep a made-up family name in the same run as the control. When the font is served as unicode-range subsets, the number of loaded faces follows the glyphs on screen, so to compare two pages' font state compare the set of loaded families (and weights), not the count.
- In a measuring script every scroll is instant — `el.scrollIntoView({block: 'center', behavior: 'instant'})`, `window.scrollTo({top: 0, behavior: 'instant'})` — or the script waits for the scroll to settle before reading a rect: under CSS `scroll-behavior: smooth` the call only starts an animation, and the next synchronous line measures the old position. After a scroll-and-return loop, assert `window.scrollY === 0` before trusting positions: a loop made instant one way and left smooth on the way back reported 562 for an edge whose true value was 721, and the "fits the first screen" check passed on it.
- Before comparing two versions of a page, put leftover state back to the same value on both sides. `page.emulate_media(media='screen')`, set for screenshots, stays in force for a later `page.pdf()`, which then prints the screen layout — call `page.emulate_media(media='print')` first (`media=None` leaves the override in place; checked on 1.62). Move the mouse to a neutral corner (`page.mouse.move(0, 0)`) and blur the focused element (`document.activeElement?.blur()`) before reading computed styles or taking screenshots: a pointer resting on a button switches on its `:hover` rule and shows up as a difference that is not in the code.

## Reference Files

- **examples/** - Examples showing common patterns:
  - `element_discovery.py` - Discovering buttons, links, and inputs on a page
  - `static_html_automation.py` - Using file:// URLs for local HTML
  - `console_logging.py` - Capturing console logs during automation
  - `mock_claude_runtime.js` - Fake of a host-injected runtime (claude.ai artifact `db`/`user`), for `page.add_init_script`
- **references/** - Load when the trigger applies:
  - `host-injected-runtime.md` - Read before testing a page that depends on `window.claude` or another object the host injects
  - `offline-and-service-worker.md` - Read before any test that uses `set_offline`, waits on a service worker, checks offline UI, or uses `page.route` on a site that registers a service worker

_Local additions (references/, mock_claude_runtime.js, the first branch of the decision tree; 2026-10-28: the ⚠ ready-signal note under Common Pitfall and four Best Practices bullets, from selector strings to timing defects; 2026-11-22: the two bullets after them, one-machine timeouts and CDN module wrappers; 2026-11-30: the bullets on web-font proof and instant scrolls; 2026-12-20: the bullets on binding values into `page.route` handlers and on resetting leftover state before a comparison) were added to this copy and are not part of the upstream skill._