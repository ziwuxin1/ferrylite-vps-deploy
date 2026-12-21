"""Run the embedded card script offline, without a browser or npm packages."""

from pathlib import Path
import re
import shutil
import subprocess
import unittest


TEMPLATE = Path(__file__).resolve().parents[1] / "scripts" / "horizon-meter.html"

FIXTURE = r"""
const assert = require('node:assert/strict');
let refresh, frames = [];
const requestAnimationFrame = callback => frames.push(callback);
class MutationObserver {
  constructor(callback) { refresh = callback; }
  disconnect() {}
  observe() {}
}
class Element {
  constructor(parts = {}) { this.parts = parts; this.children = []; }
  querySelector(selector) {
    return this.parts[selector] || this.children.find(x => '.' + x.className === selector);
  }
  append(...nodes) { this.children.push(...nodes); }
}
function card(uuid, mode, width, label, title) {
  const bar = {getAttribute: () => 'width:' + bar.width + '%', width};
  const quota = new Element({'.bar>div': bar, '.quota-pct': {textContent:label}});
  quota.title = title;
  const header = new Element({em: {textContent:mode}});
  header.lastChild = {nodeType:3, textContent:'≈ 128 GB'};
  const box = new Element({'.quota':quota, '.mini-head .used':header,
    '.mini-head .t':{textContent:mode === 'OUT' ? '周期流量' : 'Cycle I/O'},
    '.tx .nb-total b':{textContent:'≈ 104 GB'}, '.rx .nb-total b':{textContent:'≈ 24 GB'}});
  return {dataset:{uuid}, querySelector: s => s === '.mini.netbox' && box,
          quota, bar, header, box};
}
const out = card('a','OUT',12.5,'13% / 931 GB','116.4 GB / 931 GB · 仅按出站计费');
const sum = card('b','SUM',25,'25% of 512 GB','128 GB / 512 GB · Billed on in + out');
const other = card('c','OUT',18,'18% / 931 GB','');
const wrongMode = card('d','SUM',18,'18% of 931 GB','');
const stale = card('e','OUT',18,'18% / 512 GB','');
const newYear = card('f','OUT',0,'0% / 931 GB','0 B / 931 GB · 仅按出站计费');
newYear.header.lastChild.textContent = '0 B';
const document = {
  documentElement:{}, createElement: () => new Element(),
  querySelectorAll: () => [out, sum, other, wrongMode, stale, newYear]
};
Date.now = () => Date.parse('2028-02-01T00:00:00Z');
"""

CHECKS = r"""
const content = card => card.quota.children[0].children.flatMap(
  row => row.children.map(cell => cell.textContent)).join(' ');
assert.match(out.header.lastChild.textContent, /已用 ≈ 125 GB/);
assert.equal(out.box.parts['.tx .nb-total b'].textContent, '≈ 125 GB');
assert.equal(out.box.parts['.rx .nb-total b'].textContent, '≈ 24 GiB');
assert.match(content(out), /12.5%.*1 TB.*剩余 ≈ 875 GB.*每月 31 日.*2028-02-29 00:00 UTC/);
assert.match(sum.header.lastChild.textContent, /Used ≈ 137.44 GB/);
assert.match(content(sum), /25.0%.*549.76 GB.*Left ≈ 412.32 GB.*day 1.*2028-02-29 18:30 UTC/);
assert.equal(sum.box.parts['.tx .nb-total b'].textContent, '≈ 104 GiB');
for (const card of [other, wrongMode, stale]) {
  assert.equal(card.quota.children.length, 0);
  assert.equal(card.box.parts['.rx .nb-total b'].textContent, '≈ 24 GB');
}
assert.match(content(newYear), /剩余 1 TB.*2028-02-01 08:00 UTC/);
function render() {
  refresh(); refresh();
  assert.equal(frames.length, 1);
  frames.shift()();
  assert.equal(out.quota.children.length, 1);
}
out.bar.width = 95;
Date.now = () => Date.parse('2028-02-29T00:00:00Z');
render();
assert.match(content(out), /95.0%.*剩余 ≈ 50 GB.*2028-03-31 00:00 UTC/);
out.bar.width = 100;
out.quota.parts['.quota-pct'].textContent = '125% / 931 GB';
out.quota.title = '1.1 TB / 931 GB · 仅按出站计费';
Date.now = () => Date.parse('2028-12-01T08:00:00Z');
newYear.bar.width = 1e-7;
render(); render();
assert.match(content(out), /125%.*剩余 .*0 B/);
assert.match(out.header.lastChild.textContent, /1.1 TiB/);
assert.match(content(newYear), /<0.1%.*2029-01-01 08:00 UTC/);
assert.equal(newYear.header.lastChild.textContent, '已用 1 kB');
"""


class HorizonMeterTest(unittest.TestCase):
    def test_template(self):
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertEqual(html.count("__FERRY_METERS__"), 1)
        self.assertNotRegex(html, r"https?://|\b(fetch|WebSocket|XMLHttpRequest|eval)\b")

    @unittest.skipUnless(shutil.which("node"), "Node.js required for the card fixture")
    def test_live_cards(self):
        html = TEMPLATE.read_text(encoding="utf-8")
        script, = re.findall(r"<script>(.*?)</script>", html, re.S)
        script = script.replace("__FERRY_METERS__", """{
            "a":{"limit":1000000000000,"day":31,"tz":0,"mode":"up"},
            "b":{"limit":549755813888,"day":1,"tz":5.5,"mode":"sum"},
            "d":{"limit":1000000000000,"day":1,"tz":-8,"mode":"up"},
            "e":{"limit":1000000000000,"day":1,"tz":-8,"mode":"up"},
            "f":{"limit":1000000000000,"day":1,"tz":-8,"mode":"up"}
        }""")
        subprocess.run(["node", "-"], input=FIXTURE + script + CHECKS,
                       encoding="utf-8", check=True, timeout=10)
