"""임시 탐침 — 끝나면 지운다. 보낸 지문(data-sent)이 '안 찍힌' 것인지 '찍혔다 지워진' 것인지 가린다."""
from test_doc_pages import *  # noqa


def test_zz_probe(phone, repo_url, custom_token, made):
    daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    stub_share(phone)
    phone.click('#btn-edit')
    for _ in range(2):
        phone.click('tr.addrow button')
    for n, w in enumerate(('가짜 하나', '가짜 둘', '가짜 셋'), 1):
        edit_cell(phone, f'tr.item:nth-child({n}) [data-f="work"]', w)
    phone.evaluate("""() => {
      window.__log = [];
      const t0 = performance.now();
      const sheet = document.querySelector('tr.item').closest('table').parentNode;
      const say = (s) => window.__log.push(Math.round(performance.now() - t0) + 'ms ' + s);
      new MutationObserver((ms) => ms.forEach((m) => {
        if (m.type === 'attributes') say('attr data-sent -> ' + (m.target.dataset.sent ? 'set' : 'gone'));
        else say('childList +' + m.addedNodes.length + ' -' + m.removedNodes.length + ' on ' + m.target.nodeName + '.' + m.target.className);
      })).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-sent'] });
      const old = window.FoodbellDoc.load;
      window.FoodbellDoc.load = function (h) { say('LOAD called, html has data-sent: ' + /data-sent/.test(h)); return old.apply(this, arguments); };
      const b = document.getElementById('btn-send');
      new MutationObserver(() => say('btn text = ' + b.textContent)).observe(b, { childList: true, characterData: true, subtree: true });
    }""")
    send_photo(phone, 1)
    first = stamped(phone)
    phone.wait_for_timeout(4000)
    later = stamped(phone)
    log = phone.evaluate("window.__log.filter((l) => !/childList/.test(l) || /TBODY|TABLE|sheet/i.test(l))")
    print('\nPROBE first=', first, 'later=', later)
    for l in log[-40:]:
        print('   ', l)
