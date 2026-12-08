"""
Trade-Based Money Laundering Signal System — upload interface.

Run:
    pip install -r requirements.txt
    python app.py
    open http://127.0.0.1:5000

Upload a raw declaration CSV. The four-stage signaling process runs, and the
page offers two downloads: the corroborated (tier 2) declarations and the
uncorroborated (tier 1) declarations, each as full transactional data with the
signal columns appended.
"""

from __future__ import annotations

import io
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from flask import (Flask, abort, jsonify, render_template_string, request,
                   send_file)

import tbml_pipeline as pipeline

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 256 * 1024 * 1024  # 256 MB

JOBS = Path(tempfile.gettempdir()) / "tbml_jobs"
JOBS.mkdir(exist_ok=True)

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Trade-Based Money Laundering Signal System</title>
<style>
  :root{
    --ink:#1e2b32; --muted:#5b6b75; --line:#e3e8ec; --bg:#fbfbfc;
    --green:#28a745; --green-dark:#1e7e34; --blue:#1a8cd8; --amber:#f0ad4e;
  }
  *{box-sizing:border-box}
  body{margin:0;font-family:'Segoe UI',system-ui,-apple-system,Helvetica,Arial,sans-serif;
       color:var(--ink);background:#fff}

  header{display:flex;align-items:center;justify-content:space-between;
         padding:18px 34px;border-bottom:1px solid var(--line);background:#fff;
         position:relative;z-index:5}
  header h1{font-size:26px;font-weight:600;margin:0;letter-spacing:-.2px}
  /* ---------- docs dropdown ---------- */
  .dd{position:relative}
  .dd>button{background:#fff;border:1px solid var(--line);color:var(--ink);border-radius:9px;
             padding:11px 18px;font-size:16px;display:flex;align-items:center;gap:10px}
  .dd>button:hover{border-color:#b9c4cc}
  .dd .caret{transition:transform .15s}
  .dd.open .caret{transform:rotate(180deg)}
  .menu{position:absolute;right:0;top:calc(100% + 8px);background:#fff;border:1px solid var(--line);
        border-radius:10px;box-shadow:0 8px 26px rgba(20,40,60,.14);min-width:280px;padding:7px;
        display:none;z-index:40}
  .dd.open .menu{display:block}
  .menu a{display:flex;align-items:center;gap:12px;padding:12px 14px;border-radius:7px;
          color:var(--ink);text-decoration:none;font-size:16px;cursor:pointer}
  .menu a:hover{background:#f2f6f9}
  .menu a small{display:block;color:var(--muted);font-size:14px;margin-top:2px}

  /* ---------- modal ---------- */
  .veil{position:fixed;inset:0;background:rgba(14,26,36,.45);display:none;z-index:50;
        align-items:flex-start;justify-content:center;padding:52px 24px;overflow:auto}
  .veil.open{display:flex}
  .modal{background:#fff;border-radius:14px;max-width:980px;width:100%;
         box-shadow:0 22px 60px rgba(10,25,40,.3);overflow:hidden}
  .modal header{display:flex;align-items:center;justify-content:space-between;
                padding:22px 30px;border-bottom:1px solid var(--line)}
  .modal header h3{margin:0;font-size:25px;font-weight:700}
  .x{background:none;color:var(--muted);font-size:27px;padding:0 6px;line-height:1}
  .modal .body{padding:26px 30px 32px;max-height:calc(100vh - 190px);overflow:auto}
  .modal h4{font-size:20px;margin:26px 0 10px}
  .modal h4:first-child{margin-top:0}
  .modal p{font-size:16px;line-height:1.6;color:#33444f;margin:0 0 11px}
  .modal table{border-collapse:collapse;width:100%;font-size:15px;margin:12px 0 6px}
  .modal th{text-align:left;background:#f4f7f9;padding:9px 11px;border:1px solid var(--line);font-weight:600}
  .modal td{padding:9px 11px;border:1px solid var(--line);vertical-align:top}
  .modal code{background:#f1f5f8;padding:2px 6px;border-radius:4px;font-size:14px;
              font-family:Consolas,Menlo,monospace}
  .modal .req td:first-child{color:#1a6e45;font-weight:600}
  .tip{background:#f3f8fb;border-left:3px solid #1a8cd8;padding:12px 15px;border-radius:0 6px 6px 0;
       font-size:15px;color:#33444f;margin:14px 0}
  .warn{background:#fdf6ec;border-left:3px solid var(--amber)}
  .sig{border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin:0 0 16px}
  .sig .tag{display:inline-block;background:#1a8cd8;color:#fff;border-radius:5px;
            padding:3px 10px;font-size:14px;font-weight:700;margin-bottom:9px}
  .sig .tag.m{background:#c2751b}
  .sig h5{margin:0 0 8px;font-size:19px}
  .eq{font-family:Consolas,Menlo,monospace;background:#102537;color:#e8eef3;border-radius:7px;
      padding:12px 15px;font-size:15px;margin:11px 0;overflow-x:auto}
  .dlbtn{background:var(--green-dark);font-size:16px;padding:12px 20px;margin-top:6px}

  main{position:relative;min-height:calc(100vh - 71px);background:var(--bg);overflow:hidden}
  #dots{position:absolute;inset:0;pointer-events:none}
  .wrap{position:relative;z-index:2;display:grid;grid-template-columns:1fr 1fr;
        gap:60px;max-width:1700px;margin:0 auto;padding:78px 56px}

  .eyebrow{font-size:27px;color:var(--ink);margin:0 0 14px}
  h2.hero{font-size:84px;line-height:1.02;margin:0 0 34px;font-weight:700;letter-spacing:-2px}
  .lede{font-size:23px;line-height:1.5;color:var(--ink);margin:0 0 10px;max-width:620px}
  .note{font-size:22px;line-height:1.5;color:var(--ink);margin-top:46px;max-width:620px}

  .right{position:relative;display:flex;flex-direction:column;align-items:center;gap:22px}
  .pill{display:inline-flex;align-items:center;gap:10px;background:#fff;border:1px solid var(--line);
        border-radius:999px;padding:9px 22px;font-size:20px;box-shadow:0 1px 3px rgba(0,0,0,.05)}
  .pill .dot{width:11px;height:11px;border-radius:50%}

  .card{width:100%;max-width:640px;background:#fff;border:1px solid var(--line);
        box-shadow:0 2px 14px rgba(20,40,60,.07);padding:30px 32px}

  .drop{border:2px dashed #cfd8de;border-radius:6px;padding:34px 20px;text-align:center;
        transition:.15s;cursor:pointer;background:#fff}
  .drop.over{border-color:var(--blue);background:#f2f9fe}
  .drop .big{font-size:27px;color:#7c8a94}
  .drop .or{font-size:17px;color:#9aa7b0;margin:6px 0 0}

  .btnrow{display:flex;gap:10px;justify-content:center;margin-top:18px;flex-wrap:wrap}
  button{border:0;border-radius:5px;color:#fff;font-size:17px;padding:11px 18px;cursor:pointer;
         display:inline-flex;align-items:center;gap:8px;font-family:inherit}
  button:disabled{opacity:.45;cursor:not-allowed}
  .b-add{background:var(--green)} .b-go{background:var(--blue)} .b-clear{background:var(--amber)}

  .bar{height:22px;background:#e9edf0;border-radius:4px;overflow:hidden;margin-top:18px;display:none}
  .bar.show{display:block}
  .bar>i{display:block;height:100%;width:0%;transition:width .2s;
     background-image:linear-gradient(45deg,rgba(255,255,255,.22) 25%,transparent 25%,
     transparent 50%,rgba(255,255,255,.22) 50%,rgba(255,255,255,.22) 75%,transparent 75%,transparent);
     background-size:26px 26px;background-color:var(--green);animation:move 1s linear infinite}
  @keyframes move{from{background-position:0 0}to{background-position:26px 0}}
  .meter{text-align:center;font-size:16px;color:#8a98a2;margin-top:8px;min-height:20px}

  .files{margin-top:14px;font-size:17px;color:var(--muted)}
  .files div{padding:4px 0}
  .err{margin-top:14px;font-size:17px;color:#b4232a;background:#fdf2f2;border:1px solid #f3c9cb;
       border-radius:5px;padding:11px 14px;display:none}
  .err.show{display:block}

  .ready h3{margin:0 0 16px;font-size:25px;font-weight:700}
  .ok{display:flex;align-items:center;gap:9px;color:var(--green-dark);font-size:19px;margin-bottom:5px}
  .gen{font-size:17px;color:var(--muted);margin-bottom:20px}
  .counts{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:22px}
  .count{border:1px solid var(--line);border-radius:6px;padding:12px 14px}
  .count b{display:block;font-size:27px;line-height:1.2}
  .count span{font-size:16px;color:var(--muted)}
  .dl{width:100%;justify-content:center;background:var(--green-dark);font-size:20px;padding:15px}
  .sub{text-align:center;font-size:16px;margin-top:12px;color:var(--muted)}
  .sub a{color:var(--blue);text-decoration:none} .sub a:hover{text-decoration:underline}
  .again{background:none;color:var(--blue);padding:0;font-size:16px;margin-top:14px}
  .hidden{display:none}
</style>
</head>
<body>
<header>
  <h1>Trade-Based Money Laundering Signal System</h1>
  <div class="dd" id="dd">
    <button id="ddBtn">
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#5b6b75" stroke-width="2">
        <path d="M4 5h16M4 12h16M4 19h10"/></svg>
      Documentation
      <svg class="caret" width="13" height="13" viewBox="0 0 24 24" fill="none"
           stroke="#5b6b75" stroke-width="2.4"><path d="M5 9l7 7 7-7"/></svg>
    </button>
    <div class="menu">
      <a data-open="fmt">📄 <span>Format of Input File<small>Required columns and a template</small></span></a>
      <a data-open="sig">📊 <span>Signal Details<small>What each signal measures, in plain terms</small></span></a>
    </div>
  </div>
</header>

<main>
  <canvas id="dots"></canvas>
  <div class="wrap">
    <div>
      <p class="eyebrow">Trade-Based Money Laundering Tracker</p>
      <h2 class="hero">Upload your<br>Dataset</h2>
      <p class="lede">Get started by uploading your raw declaration data.</p>
      <p class="lede">The four-stage signaling process runs automatically and returns a
         ranked, tiered lead queue.</p>
      <p class="note">Datasets will automatically generate signals to help you detect TBML.</p>
    </div>

    <div class="right">
      <span class="pill"><span class="dot" style="background:#1a8cd8"></span> Upload</span>

      <!-- ---------- state 1: upload ---------- -->
      <div class="card" id="cardUpload">
        <div class="drop" id="drop">
          <p class="big">Drag &amp; drop files here</p>
          <p class="or">or</p>
        </div>
        <div class="btnrow">
          <button class="b-add" id="bAdd">＋ Add files…</button>
          <button class="b-go"  id="bGo" disabled>⬆ Start upload</button>
          <button class="b-clear" id="bClear" disabled>⊘ Remove all</button>
        </div>
        <input type="file" id="file" accept=".csv,text/csv" class="hidden">
        <div class="files" id="files"></div>
        <div class="bar" id="bar"><i id="fill"></i></div>
        <div class="meter" id="meter"></div>
        <div class="err" id="err"></div>
      </div>

      <!-- ---------- state 2: ready ---------- -->
      <div class="card ready hidden" id="cardReady">
        <h3>Data for all nodes</h3>
        <div class="ok">
          <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="#1e7e34" stroke-width="2.5">
            <circle cx="12" cy="12" r="10"/><path d="M7.5 12.5l3 3 6-6.5"/></svg>
          Your data is up to date
        </div>
        <p class="gen" id="gen"></p>
        <div class="counts">
          <div class="count"><b id="n2" style="color:#1e7e34">—</b><span>Tier 2 · corroborated</span></div>
          <div class="count"><b id="n1" style="color:#c2751b">—</b><span>Tier 1 · uncorroborated</span></div>
          <div class="count"><b id="n0">—</b><span>Tier 0 · no evidence</span></div>
          <div class="count"><b id="nt">—</b><span>Declarations ranked</span></div>
        </div>
        <button class="dl" id="bDl">⬇ Download Data</button>
        <p class="sub">Two files: tier&nbsp;2 and tier&nbsp;1 alarms ·
           <a href="#" id="zip">download as one zip</a></p>
        <button class="again" id="bAgain">Upload a different dataset</button>
      </div>

      <span class="pill"><span class="dot" style="background:#2bb3a3"></span> Datasets</span>
    </div>
  </div>
</main>

<!-- ============ modal: format of input file ============ -->
<div class="veil" id="vFmt">
<div class="modal">
  <header><h3>Format of Input File</h3><button class="x" data-close>&times;</button></header>
  <div class="body">
    <p>One CSV file, one row per declaration line. The six columns below must be present and
       spelled exactly as shown. Every other column in your file is carried straight through to
       the output, so you lose nothing by including them.</p>

    <h4>Required columns</h4>
    <table class="req">
      <tr><th style="width:22%">Column</th><th style="width:15%">Type</th>
          <th style="width:45%">What it is</th><th style="width:18%">Example</th></tr>
      <tr><td>HS6 Code</td><td>6 digits</td>
          <td>Harmonised System product code. Leading zeros are restored automatically, so
              <code>80620</code> is read as <code>080620</code>.</td><td><code>580620</code></td></tr>
      <tr><td>Flow</td><td>text</td>
          <td>Direction of trade. <code>Import</code> or <code>Export</code>.</td><td><code>Import</code></td></tr>
      <tr><td>Net Mass</td><td>number &gt; 0</td>
          <td>Net weight of the line in kilograms. Denominator of the unit value.</td><td><code>10395.0</code></td></tr>
      <tr><td>Item Price</td><td>number &gt; 0</td>
          <td>Declared invoice value of the line, one currency throughout the file.</td><td><code>156864.99</code></td></tr>
      <tr><td>Partner Country</td><td>ISO3</td>
          <td>The counterparty's country.</td><td><code>HKG</code></td></tr>
      <tr><td>Country of Consignment</td><td>ISO3</td>
          <td>Where the goods were actually shipped from.</td><td><code>SGP</code></td></tr>
    </table>

    <h4>Strongly recommended</h4>
    <table>
      <tr><th style="width:22%">Column</th><th>Why</th></tr>
      <tr><td>Declaration ID</td>
          <td>A unique identifier per line. Without it you cannot trace a lead in the output back
              to the declaration in your own system.</td></tr>
    </table>

    <h4>Carried through untouched</h4>
    <p>Anything else you include appears in both output files beside the signal columns. Typical
       ASYCUDA fields: <code>Date</code>, <code>Office ID</code>, <code>Customs Regime</code>,
       <code>Goods Use</code>, <code>Payment Type</code>, <code>Mode of Transport</code>,
       <code>Declarant ID</code>, <code>Trader ID</code>, <code>Counterparty ID</code>,
       <code>Country of Origin</code>, <code>Tax Rate</code>, <code>Tax Type</code>,
       <code>Origin Proof</code>, <code>Quantity</code>, <code>Quantity Unit</code>.</p>
    <p><b>Country of Origin is deliberately not used by any signal.</b> Origin differing from
       consignment describes ordinary processing trade, where inputs are imported, transformed and
       re-exported. It fires on most of a garment-exporting country's file and carries no information.</p>

    <h4>What happens to imperfect rows</h4>
    <table>
      <tr><th style="width:38%">Situation</th><th>Effect</th></tr>
      <tr><td>Net Mass or Item Price missing, zero or negative</td>
          <td>Signal A abstains for that row. It is still scored on B and C and still ranked.
              The row shows <code>2 of 3</code> in the assessed column.</td></tr>
      <tr><td>Fewer than 5 declarations in the same HS6 and flow</td>
          <td>Signal A abstains: there are not enough comparable prices to judge against.</td></tr>
      <tr><td>Unknown or blank country code</td>
          <td>Treated as its own country. It will not match the secrecy list.</td></tr>
      <tr><td>Duplicate Declaration IDs</td>
          <td>Processed normally. Nothing is merged or dropped.</td></tr>
    </table>

    <div class="tip">Encoding is handled for you. UTF-8, UTF-8 with BOM and Latin-1 are all tried in
      turn, which matters because customs exports often carry accented characters in description
      fields. Upload limit is 256&nbsp;MB.</div>

    <div class="tip warn"><b>Minimum size.</b> The gravity signal fits across partner-by-chapter
      corridors, so a file of a few dozen rows will not produce a meaningful model. A full quarter
      of declarations is the right unit of analysis.</div>

    <h4>Template</h4>
    <p>A CSV with the correct headers and three example rows. Replace the examples with your data.</p>
    <button class="dlbtn" onclick="location.href='/template'">&#11015; Download template CSV</button>
  </div>
</div></div>

<!-- ============ modal: signal details ============ -->
<div class="veil" id="vSig">
<div class="modal">
  <header><h3>Signal Details</h3><button class="x" data-close>&times;</button></header>
  <div class="body">
    <p>Three signals ask whether a declaration is <b>unusual</b>. A fourth asks only how much
       <b>money</b> is involved. Think of the first three as three inspectors who cannot talk to
       each other and who each look at something completely different.</p>

    <!-- ---------- A ---------- -->
    <div class="sig">
      <span class="tag">SIGNAL A</span>
      <h5>Price per kilogram &mdash; is this invoice priced like its peers?</h5>
      <p>Take the declared value and divide by the weight. Now compare that figure against every
         other shipment of the <i>same product in the same direction</i>. If a kilo of knitted
         fabric normally costs $14 and this one says $340, or says $0.40, that is worth a look.</p>
      <p><b>Both directions count.</b> Money leaves a country through shipments priced too high and
         shipments priced too low, so the signal measures distance from normal, not direction.</p>
      <svg viewBox="0 0 880 150" style="width:100%;max-width:880px">
        <line x1="40" y1="100" x2="840" y2="100" stroke="#c8d2dc" stroke-width="2"/>
        <text x="40" y="128" font-size="13" fill="#5b6b75">cheap</text>
        <text x="790" y="128" font-size="13" fill="#5b6b75">expensive</text>
        <line x1="440" y1="46" x2="440" y2="110" stroke="#5b6b75" stroke-width="2" stroke-dasharray="4 3"/>
        <text x="440" y="38" font-size="13" fill="#33444f" text-anchor="middle">peer median $14/kg</text>
        <g fill="#8fa6b5">
          <circle cx="372" cy="100" r="7"/><circle cx="400" cy="100" r="7"/><circle cx="420" cy="100" r="7"/>
          <circle cx="438" cy="100" r="7"/><circle cx="455" cy="100" r="7"/><circle cx="474" cy="100" r="7"/>
          <circle cx="498" cy="100" r="7"/><circle cx="516" cy="100" r="7"/>
        </g>
        <circle cx="108" cy="100" r="11" fill="#c2751b"/>
        <text x="108" y="78" font-size="13" fill="#c2751b" text-anchor="middle" font-weight="700">$0.40/kg</text>
        <circle cx="782" cy="100" r="11" fill="#c2751b"/>
        <text x="782" y="78" font-size="13" fill="#c2751b" text-anchor="middle" font-weight="700">$340/kg</text>
        <text x="440" y="146" font-size="13" fill="#5b6b75" text-anchor="middle">both tails are flagged</text>
      </svg>
      <div class="eq">A = | ln u &minus; median(ln u) | / (1.4826 &middot; MAD)&nbsp;&nbsp;&nbsp;u = value &divide; net mass</div>
      <p>The median and MAD are used instead of the mean and standard deviation because if some of
         the prices in a product line are manipulated, an average quietly absorbs the manipulation
         and the outliers stop looking like outliers.</p>
    </div>

    <!-- ---------- B ---------- -->
    <div class="sig">
      <span class="tag">SIGNAL B</span>
      <h5>Shipment size &mdash; is this bigger than the trade route should carry?</h5>
      <p>Big economies trade more than small ones, and big product categories move more than niche
         ones. A gravity equation, the standard workhorse of international trade economics, predicts
         what a route should carry from those two facts. The signal measures how far a consignment
         sits above that prediction.</p>
      <svg viewBox="0 0 880 170" style="width:100%;max-width:880px">
        <text x="20" y="38" font-size="14" fill="#33444f">Bangladesh &rarr; a small partner, niche chapter</text>
        <rect x="20" y="50" width="150" height="26" fill="#8fa6b5" rx="3"/>
        <text x="182" y="69" font-size="13" fill="#5b6b75">gravity expects this much</text>
        <rect x="20" y="86" width="520" height="26" fill="#c2751b" rx="3"/>
        <text x="552" y="105" font-size="13" fill="#c2751b" font-weight="700">this consignment</text>
        <line x1="170" y1="44" x2="170" y2="124" stroke="#33444f" stroke-width="1.6" stroke-dasharray="4 3"/>
        <text x="20" y="152" font-size="13" fill="#5b6b75">The gap between the two bars is the signal.</text>
      </svg>
      <div class="eq">ln X&#770; = &beta;&#8320; + &beta;&#8321; ln(partner mass) + &beta;&#8322; ln(product mass)
        &nbsp;&nbsp;&nbsp; B = ln(value) &minus; ln(X&#770; &divide; declarations in corridor)</div>
    </div>

    <!-- ---------- C ---------- -->
    <div class="sig">
      <span class="tag">SIGNAL C</span>
      <h5>Routing &mdash; where did the goods travel, and who is being paid?</h5>
      <p>A simple count of three conditions. Each one true adds one point.</p>
      <svg viewBox="0 0 880 150" style="width:100%;max-width:880px">
        <g font-size="14" fill="#33444f">
          <rect x="20" y="24" width="258" height="46" rx="7" fill="#f3f8fb" stroke="#1a8cd8"/>
          <text x="36" y="46">1. The partner is in a</text><text x="36" y="63">secrecy jurisdiction</text>
          <rect x="300" y="24" width="258" height="46" rx="7" fill="#f3f8fb" stroke="#1a8cd8"/>
          <text x="316" y="46">2. The consignment country</text><text x="316" y="63">is in one</text>
          <rect x="580" y="24" width="280" height="46" rx="7" fill="#f3f8fb" stroke="#1a8cd8"/>
          <text x="596" y="46">3. Partner and consignment</text><text x="596" y="63">differ: goods went via a third place</text>
        </g>
        <text x="20" y="104" font-size="14" fill="#33444f">
          Example: paid to Hong Kong, shipped from Singapore &rarr;
          <tspan font-weight="700" fill="#c2751b">score 3</tspan></text>
        <text x="20" y="130" font-size="13" fill="#5b6b75">
          Country of origin is not used. Made in one country and shipped from another is ordinary processing trade.</text>
      </svg>
    </div>

    <!-- ---------- M ---------- -->
    <div class="sig">
      <span class="tag m">SIGNAL M</span>
      <h5>Materiality &mdash; how much money is at stake?</h5>
      <p>Simply how large the declared value is, as a percentile. <b>This one never decides whether a
         declaration is suspicious.</b> A launderer has no reason to make a shipment smaller, because
         smaller means less money moved, so size says nothing about guilt. It only decides what to
         look at first among declarations the other three already agreed about.</p>
      <div class="eq">M = rank(value) &divide; n &nbsp;&nbsp;&nbsp; priority = anomaly &times; M</div>
    </div>

    <!-- ---------- how they combine ---------- -->
    <h4>How the four fit together</h4>
    <p>Count how many of A, B and C fired. That count sets the tier, and the tier is what decides
       the order. Materiality only breaks ties <i>inside</i> a tier, so a huge shipment with one
       signal firing can never outrank a small one with two.</p>
    <svg viewBox="0 0 880 210" style="width:100%;max-width:880px">
      <text x="20" y="20" font-size="14" fill="#33444f" font-weight="700">
        Share of declarations that turned out to be fraud, measured on 47,967 declarations</text>
      <line x1="196" y1="34" x2="196" y2="186" stroke="#c8d2dc"/>
      <g font-size="14">
        <text x="186" y="59" text-anchor="end" fill="#33444f">Tier 2 &middot; corroborated</text>
        <rect x="196" y="44" width="563" height="22" fill="#1a6e45" rx="3"/>
        <text x="769" y="60" fill="#1a6e45" font-weight="700">45.1%</text>

        <text x="186" y="104" text-anchor="end" fill="#33444f">Tier 1 &middot; uncorroborated</text>
        <rect x="196" y="89" width="244" height="22" fill="#c2751b" rx="3"/>
        <text x="450" y="105" fill="#c2751b" font-weight="700">19.5%</text>

        <text x="186" y="149" text-anchor="end" fill="#33444f">Tier 0 &middot; no evidence</text>
        <rect x="196" y="134" width="71" height="22" fill="#8fa6b5" rx="3"/>
        <text x="277" y="150" fill="#5b6b75" font-weight="700">5.7%</text>
      </g>
      <line x1="320" y1="34" x2="320" y2="178" stroke="#b4232a" stroke-width="1.6" stroke-dasharray="5 4"/>
      <text x="326" y="178" font-size="13" fill="#b4232a">9.9% &mdash; the rate if you picked at random</text>
    </svg>

    <h4>Signal A is the one doing most of the work</h4>
    <p>Breaking the same 47,967 declarations down by exactly which signals fired shows a clean
       split. Every combination containing A lands at 39% or above. Every combination without A
       lands at 17% or below.</p>
    <svg viewBox="0 0 880 250" style="width:100%;max-width:880px">
      <line x1="150" y1="20" x2="150" y2="228" stroke="#c8d2dc"/>
      <g font-size="14">
        <text x="140" y="36" text-anchor="end" fill="#33444f">A &middot; B &middot; C</text>
        <rect x="150" y="22" width="548" height="19" fill="#1a6e45" rx="3"/><text x="708" y="37" fill="#1a6e45" font-weight="700">78.2%</text>
        <text x="140" y="64" text-anchor="end" fill="#33444f">A &middot; B</text>
        <rect x="150" y="50" width="524" height="19" fill="#1a6e45" rx="3"/><text x="684" y="65" fill="#1a6e45" font-weight="700">74.8%</text>
        <text x="140" y="92" text-anchor="end" fill="#33444f">A only</text>
        <rect x="150" y="78" width="279" height="19" fill="#2e8b57" rx="3"/><text x="439" y="93" fill="#2e8b57" font-weight="700">39.9%</text>
        <text x="140" y="120" text-anchor="end" fill="#33444f">A &middot; C</text>
        <rect x="150" y="106" width="277" height="19" fill="#2e8b57" rx="3"/><text x="437" y="121" fill="#2e8b57" font-weight="700">39.6%</text>
        <text x="140" y="148" text-anchor="end" fill="#33444f">B &middot; C</text>
        <rect x="150" y="134" width="116" height="19" fill="#c2751b" rx="3"/><text x="276" y="149" fill="#c2751b" font-weight="700">16.5%</text>
        <text x="140" y="176" text-anchor="end" fill="#33444f">C only</text>
        <rect x="150" y="162" width="90" height="19" fill="#c2751b" rx="3"/><text x="250" y="177" fill="#c2751b" font-weight="700">12.8%</text>
        <text x="140" y="204" text-anchor="end" fill="#33444f">B only</text>
        <rect x="150" y="190" width="46" height="19" fill="#8fa6b5" rx="3"/><text x="206" y="205" fill="#5b6b75" font-weight="700">6.5%</text>
      </g>
      <line x1="220" y1="18" x2="220" y2="220" stroke="#b4232a" stroke-width="1.6" stroke-dasharray="5 4"/>
      <text x="226" y="234" font-size="13" fill="#b4232a">9.9% random baseline</text>
    </svg>
    <div class="tip"><b>Practical consequence.</b> In the Tier&nbsp;1 file, filter the
      <code>fired_labels</code> column to <code>A</code> and work those rows first. They run at
      39.9%, which is better than the <code>B&nbsp;&middot;&nbsp;C</code> rows sitting in your
      Tier&nbsp;2 file at 16.5%.</div>
  </div>
</div></div>

<script>
// ---------- decorative scatter, matching the reference layout ----------
(function(){
  const c=document.getElementById('dots'), x=c.getContext('2d');
  function draw(){
    const m=document.querySelector('main');
    c.width=m.clientWidth; c.height=m.clientHeight;
    const warm=['#4a9fe0','#f4c543','#e8683c','#7ec8e3','#f0953f','#c4d94e','#e85d8a'];
    const cool=['#2bb3a3','#59c9bc','#7fd6cb','#38b5a8'];
    const blob=(cx,cy,r,n,pal)=>{
      for(let i=0;i<n;i++){
        const a=Math.random()*6.283, d=Math.pow(Math.random(),.62)*r;
        x.globalAlpha=.25+Math.random()*.6;
        x.fillStyle=pal[(Math.random()*pal.length)|0];
        x.beginPath();x.arc(cx+Math.cos(a)*d,cy+Math.sin(a)*d*.8,
                            1+Math.random()*4.2,0,6.283);x.fill();
      }
    };
    blob(c.width*.76,c.height*.21,c.width*.23,900,warm);
    blob(c.width*.80,c.height*.80,c.width*.17,520,cool);
    blob(c.width*.62,c.height*.58,c.width*.07,150,['#e8683c','#f0953f']);
    x.globalAlpha=1;
  }
  draw(); addEventListener('resize',draw);
})();

// ---------- documentation dropdown + modals ----------
const dd=document.getElementById('dd');
dd.querySelector('#ddBtn').onclick=e=>{e.stopPropagation();dd.classList.toggle('open');};
document.addEventListener('click',()=>dd.classList.remove('open'));
dd.querySelectorAll('.menu a').forEach(a=>a.onclick=e=>{
  e.preventDefault();dd.classList.remove('open');
  document.getElementById(a.dataset.open==='fmt'?'vFmt':'vSig').classList.add('open');
  document.body.style.overflow='hidden';
});
function shut(){document.querySelectorAll('.veil').forEach(v=>v.classList.remove('open'));
                document.body.style.overflow='';}
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=shut);
document.querySelectorAll('.veil').forEach(v=>v.addEventListener('click',e=>{if(e.target===v)shut();}));
document.addEventListener('keydown',e=>{if(e.key==='Escape')shut();});

// ---------- upload ----------
const $=id=>document.getElementById(id);
let chosen=null;

function show(f){
  chosen=f;
  $('files').innerHTML = f ? `<div>📄 ${f.name} · ${(f.size/1024).toFixed(1)} KB</div>` : '';
  $('bGo').disabled=!f; $('bClear').disabled=!f;
  $('err').classList.remove('show');
}
$('bAdd').onclick=()=>$('file').click();
$('file').onchange=e=>show(e.target.files[0]||null);
$('bClear').onclick=()=>{$('file').value='';show(null);
  $('bar').classList.remove('show');$('meter').textContent='';};

const drop=$('drop');
drop.onclick=()=>$('file').click();
['dragenter','dragover'].forEach(t=>drop.addEventListener(t,e=>{
  e.preventDefault();drop.classList.add('over');}));
['dragleave','drop'].forEach(t=>drop.addEventListener(t,e=>{
  e.preventDefault();drop.classList.remove('over');}));
drop.addEventListener('drop',e=>show(e.dataTransfer.files[0]||null));

$('bGo').onclick=()=>{
  if(!chosen) return;
  const fd=new FormData(); fd.append('file',chosen);
  const xhr=new XMLHttpRequest(); const t0=Date.now();
  $('bar').classList.add('show'); $('err').classList.remove('show');
  $('bGo').disabled=true; $('bAdd').disabled=true;

  xhr.upload.onprogress=e=>{
    if(!e.lengthComputable) return;
    const p=e.loaded/e.total, s=Math.max((Date.now()-t0)/1000,.001);
    $('fill').style.width=(p*100)+'%';
    $('meter').textContent=
      `${((e.loaded/1024*8)/s).toFixed(2)} kbit/s | ${new Date(s*1000).toISOString().substr(11,8)}`
      +` | ${(p*100).toFixed(2)} % | ${(e.loaded/1024).toFixed(2)} KB / ${(e.total/1024).toFixed(2)} KB`;
  };
  xhr.onload=()=>{
    $('bAdd').disabled=false;
    let r={}; try{ r=JSON.parse(xhr.responseText);}catch(_){}
    if(xhr.status!==200){
      $('fill').style.width='0%'; $('bar').classList.remove('show');
      $('meter').textContent=''; $('bGo').disabled=false;
      $('err').textContent=r.error||'Upload failed.'; $('err').classList.add('show'); return;
    }
    $('fill').style.width='100%';
    $('meter').textContent='Processing complete.';
    ready(r);
  };
  xhr.onerror=()=>{
    $('bGo').disabled=false; $('bAdd').disabled=false;
    $('err').textContent='Network error during upload.'; $('err').classList.add('show');
  };
  xhr.open('POST','/upload'); xhr.send(fd);
};

// ---------- ready state ----------
let job=null;
function ready(r){
  job=r.job;
  $('n2').textContent=r.tier2.toLocaleString();
  $('n1').textContent=r.tier1.toLocaleString();
  $('n0').textContent=r.tier0.toLocaleString();
  $('nt').textContent=r.total.toLocaleString();
  $('gen').textContent='Last generated on '+r.generated;
  $('zip').href=`/download/${job}/bundle`;
  $('cardUpload').classList.add('hidden');
  $('cardReady').classList.remove('hidden');
}
function grab(url){
  const a=document.createElement('a'); a.href=url; a.download='';
  document.body.appendChild(a); a.click(); a.remove();
}
$('bDl').onclick=()=>{
  grab(`/download/${job}/tier2`);
  setTimeout(()=>grab(`/download/${job}/tier1`),900);
};
$('bAgain').onclick=()=>{
  $('cardReady').classList.add('hidden');
  $('cardUpload').classList.remove('hidden');
  $('file').value=''; show(null);
  $('bar').classList.remove('show'); $('fill').style.width='0%'; $('meter').textContent='';
  $('bGo').disabled=true;
};
</script>
</body>
</html>"""


@app.get("/")
def home():
    return render_template_string(PAGE)


TEMPLATE_ROWS = """HS6 Code,Flow,Net Mass,Item Price,Partner Country,Country of Consignment,Declaration ID,Date,Trader ID,Counterparty ID,Customs Regime,Payment Type,Quantity,Quantity Unit
580620,Import,10395.0,156864.99,HKG,SGP,10000001,2026-01-14,BD4WQ1X8,CP83MM20,Home consumption,Back-to-back LC,17408,u
271019,Export,432508.03,127616.51,KOR,KOR,10000002,2026-01-14,BD3VA2JX,CP51KK07,Outright export,LC at sight,432508.03,kg
870323,Import,2386.54,74236.70,JPN,JPN,10000003,2026-01-15,BD9JF3ST,CP11QQ44,Home consumption,Contract (TT),4,u
"""


@app.get("/template")
def template():
    buffer = io.BytesIO(TEMPLATE_ROWS.encode("utf-8-sig"))
    return send_file(buffer, as_attachment=True,
                     download_name="tbml_input_template.csv", mimetype="text/csv")


@app.post("/upload")
def upload():
    uploaded = request.files.get("file")
    if uploaded is None or uploaded.filename == "":
        return jsonify(error="No file was selected."), 400
    if not uploaded.filename.lower().endswith((".csv", ".txt")):
        return jsonify(error="Please upload a CSV file."), 400

    try:
        frame = pipeline.read_declarations(uploaded.stream)
        scored = pipeline.run(frame)
    except pipeline.PipelineError as exc:
        return jsonify(error=str(exc)), 400
    except Exception as exc:  # noqa: BLE001 - surface the reason to the analyst
        return jsonify(error=f"Could not process the file: {exc}"), 400

    job = uuid.uuid4().hex[:12]
    folder = JOBS / job
    folder.mkdir(parents=True, exist_ok=True)
    stem = Path(uploaded.filename).stem
    pipeline.tier_table(scored, 2).to_csv(folder / f"{stem}_tier2_corroborated.csv",
                                          index=False, encoding="utf-8-sig")
    pipeline.tier_table(scored, 1).to_csv(folder / f"{stem}_tier1_uncorroborated.csv",
                                          index=False, encoding="utf-8-sig")

    summary = pipeline.summarise(scored)
    summary["job"] = job
    summary["generated"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    return jsonify(summary)


def _one(job: str, tier: int) -> Path:
    folder = JOBS / job
    if not folder.is_dir():
        abort(404)
    needle = "_tier2_" if tier == 2 else "_tier1_"
    for path in folder.glob("*.csv"):
        if needle in path.name:
            return path
    abort(404)


@app.get("/download/<job>/<which>")
def download(job: str, which: str):
    if not job.isalnum():
        abort(404)
    if which in ("tier1", "tier2"):
        path = _one(job, 2 if which == "tier2" else 1)
        return send_file(path, as_attachment=True, download_name=path.name,
                         mimetype="text/csv")
    if which == "bundle":
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for tier in (2, 1):
                path = _one(job, tier)
                archive.write(path, arcname=path.name)
        buffer.seek(0)
        return send_file(buffer, as_attachment=True,
                         download_name="tbml_alarms.zip", mimetype="application/zip")
    abort(404)


if __name__ == "__main__":
    try:
        app.run(host="127.0.0.1", port=5000, debug=False)
    finally:
        shutil.rmtree(JOBS, ignore_errors=True)
