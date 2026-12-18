#set document(title: [Example project: guide for Ana Example], author: "pprl")
#set page(paper: "us-letter", margin: 0.75in, numbering: "1 of 1")
#set text(font: "Libertinus Serif", size: 10.5pt, lang: "en")
#set par(justify: false, spacing: 0.75em)
#set list(spacing: 0.5em)
#show raw: set text(font: "DejaVu Sans Mono")
#show heading: set block(above: 1.3em, below: 0.6em)
#show heading.where(level: 1): set text(size: 16pt)
#show heading.where(level: 2): set text(size: 11.5pt)
#show link: set text(fill: rgb("#2b5a9e"))
#set table(
  stroke: (_, y) => (bottom: 0.5pt + luma(200)),
  inset: (x: 4pt, y: 3.5pt),
  align: left + top,
)
#show table.cell.where(y: 0): strong

#let muted = rgb("#5c5c66")
// A step's box to tick and its letter, which start its heading.
#let step(body) = {
  box(width: 0.8em, height: 0.8em, stroke: 0.8pt, baseline: 0.05em)
  h(0.5em)
  text(fill: muted, weight: "regular", body)
}
// The steps of the process that a step holds, at the end of its heading.
#let pprl-step(body) = text(fill: muted, weight: "regular", body)
// Commands to type, each on a line of its own that never wraps. A command
// too wide for the line is set smaller until it fits. Raw text is set at
// 0.8em, so 11.25pt gives 9pt.
#let cmd(..commands) = layout(size => {
  let inset = 5pt
  let body = commands.pos().join("\n")
  let full = measure(text(size: 11.25pt, raw(body, block: true))).width
  let room = size.width - 2 * inset
  let fitted = if full > room { 11.25pt * (room / full) * 0.995 } else { 11.25pt }
  block(
    width: 100%,
    inset: inset,
    radius: 2pt,
    fill: luma(242),
    breakable: false,
    text(size: fitted, raw(body, block: true)),
  )
})
// A command in a sentence, which never breaks across lines.
#let ic(body) = box(text(size: 0.9em, raw(body)))
// A file or folder, and a column or value.
#let file(body) = text(size: 0.9em, raw(body))
#let code(body) = text(size: 0.9em, raw(body))
// A note the reader must not miss.
#let note(body) = block(
  breakable: false,
  stroke: (left: 3pt + rgb("#8a4b00")),
  inset: (left: 0.9em, y: 0.25em),
  body,
)
// The process diagram, drawn as SVG, as large as fits in the rest of the page.
#let diagram(svg) = block(
  height: 1fr,
  image(bytes(svg), format: "svg", width: 100%, height: 100%, fit: "contain"),
)
// The closing lines of the guide.
#let generated-by(body) = {
  v(1.5em)
  line(length: 100%, stroke: 0.5pt + luma(200))
  text(size: 0.9em, fill: muted, body)
}

= Example project: guide for Ana Example

#text(fill: muted)[pprl-kit 5.0.0.
Questions: Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).]

#line(length: 100%, stroke: 0.5pt + luma(200))

== The whole process

Each row is a step of the project. Your lane is highlighted, and the steps you take no part in are faded.

#diagram(```svg
<svg xmlns="http://www.w3.org/2000/svg" class="pprl-process" role="img" viewBox="0 0 950 1122" width="950" height="1122" aria-labelledby="process-title process-desc">
<title id="process-title">The steps of a project, with the site participant&#x27;s steps highlighted</title>
<desc id="process-desc">1. The coordinator: pprl invite.
2. Invitation and guide, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
3. Each site participant and the link agent and the merge agent and the recipient: pprl init.
4. Public key, by encrypted email, from each site participant and the link agent and the merge agent and the recipient to the coordinator.
5. The coordinator: pprl bundles.
6. Bundle, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
7. Each site participant: Export tables.
8. Each site participant: pprl select.
9. Each site participant: Export identifiers.
10. Each site participant: pprl clean.
11. Each site participant: pprl hash.
12. Hash file, through the pair&#x27;s secure channel, from each site participant to the link agent.
13. The link agent: pprl link.
14. Linkage file, through the pair&#x27;s secure channel, from the link agent to each site participant.
15. Each site participant: pprl pack.
16. Tables file, through the pair&#x27;s secure channel, from each site participant to the merge agent.
17. The merge agent: pprl merge.
18. Merge file, through the pair&#x27;s secure channel, from the merge agent to the recipient.
19. The recipient: pprl unpack.
20. The recipient: Move to approved storage.
21. Confirmation, by encrypted email, from the recipient to the coordinator.
22. Signal to wrap up, by encrypted email, from the coordinator to each site participant and the link agent and the merge agent and the recipient.
23. Each site participant and the link agent and the merge agent and the recipient: pprl destroy.
24. Receipt, by encrypted email, from each site participant and the link agent and the merge agent and the recipient to the coordinator.
25. The coordinator: pprl report.
26. The coordinator: pprl destroy.</desc>
<style>
.pprl-process .backdrop { fill: #ffffff; }
.pprl-process { width: 100%; height: auto; max-width: 950px; }
.pprl-process text { font: 11px system-ui, sans-serif; fill: #1d1d1f; }
.pprl-process .band.shaded { fill: #f0f0f4; }
.pprl-process .band { fill: none; }
.pprl-process .number, .pprl-process .number-heading {
  font-size: 12px; font-weight: 600; text-anchor: middle;
}
.pprl-process .lane rect { fill: none; stroke: #1d1d1f; stroke-width: 1; }
.pprl-process .lane text { font-size: 12px; font-weight: 600; text-anchor: middle; }
.pprl-process .lane.own rect { fill: #1d1d1f; stroke-width: 3; }
.pprl-process .lane.own text { fill: #ffffff; }
.pprl-process .lifeline { stroke: #b0b0ba; stroke-width: 1; }
.pprl-process .lifeline.own { stroke: #1d1d1f; stroke-width: 3; }
.pprl-process .pill rect { fill: #ffffff; stroke: #6e6e7a; }
.pprl-process .pill rect { stroke-width: 1.5; }
.pprl-process .pill.command rect { fill: #f6f6f9; }
.pprl-process .pill.action rect { stroke-dasharray: 4 3; }
.pprl-process .pill text, .pprl-process .label { text-anchor: middle; }
.pprl-process .email line { stroke: #2a7f62; stroke-width: 3; }
.pprl-process .email polygon { fill: #2a7f62; }
.pprl-process .channel polygon { fill: #1f6aa5; }
.pprl-process .channel text { font-size: 12px; font-weight: 700; }
.pprl-process .channel text { fill: #ffffff; }
.pprl-process .label-back { fill: #ffffff; }
.pprl-process .label-back.shaded { fill: #f0f0f4; }
.pprl-process .faded { opacity: 0.2; }
.pprl-process .item path, .pprl-process .item line { fill: none; stroke-width: 3; }
.pprl-process .item .back { stroke: #f0f0f4; stroke-width: 6; }
.pprl-process .item .edge { stroke: #ffffff; stroke-width: 7; }
.pprl-process .item circle { fill: #ffffff; stroke-width: 2.5; }
.pprl-process .item text { font-weight: 700; }
</style>
<rect class="backdrop" x="0" y="0" width="950" height="1122"/>
<text class="number-heading" x="28" y="22">Step</text>
<g class="lane" data-role="coordinator"><rect x="60" y="2" width="160" height="32" rx="4"/><text x="140" y="22">Coordinator</text></g>
<g class="lane own" data-role="site"><rect x="238" y="2" width="160" height="32" rx="4"/><text x="318" y="22">Site participant</text></g>
<g class="lane" data-role="link"><rect x="416" y="2" width="160" height="32" rx="4"/><text x="496" y="22">Link agent</text></g>
<g class="lane" data-role="merge"><rect x="594" y="2" width="160" height="32" rx="4"/><text x="674" y="22">Merge agent</text></g>
<g class="lane" data-role="recipient"><rect x="772" y="2" width="160" height="32" rx="4"/><text x="852" y="22">Recipient</text></g>
<g class="bands">
<rect class="band" data-step="1" x="0" y="42" width="950" height="40"/>
<rect class="band shaded" data-step="2" x="0" y="82" width="950" height="40"/>
<rect class="band" data-step="3" x="0" y="122" width="950" height="40"/>
<rect class="band shaded" data-step="4" x="0" y="162" width="950" height="40"/>
<rect class="band" data-step="5" x="0" y="202" width="950" height="40"/>
<rect class="band shaded" data-step="6" x="0" y="242" width="950" height="40"/>
<rect class="band" data-step="7" x="0" y="282" width="950" height="40"/>
<rect class="band shaded" data-step="8" x="0" y="322" width="950" height="40"/>
<rect class="band" data-step="9" x="0" y="362" width="950" height="40"/>
<rect class="band shaded" data-step="10" x="0" y="402" width="950" height="40"/>
<rect class="band" data-step="11" x="0" y="442" width="950" height="40"/>
<rect class="band shaded" data-step="12" x="0" y="482" width="950" height="40"/>
<rect class="band" data-step="13" x="0" y="522" width="950" height="40"/>
<rect class="band shaded" data-step="14" x="0" y="562" width="950" height="40"/>
<rect class="band" data-step="15" x="0" y="602" width="950" height="40"/>
<rect class="band shaded" data-step="16" x="0" y="642" width="950" height="40"/>
<rect class="band" data-step="17" x="0" y="682" width="950" height="40"/>
<rect class="band shaded" data-step="18" x="0" y="722" width="950" height="40"/>
<rect class="band" data-step="19" x="0" y="762" width="950" height="40"/>
<rect class="band shaded" data-step="20" x="0" y="802" width="950" height="40"/>
<rect class="band" data-step="21" x="0" y="842" width="950" height="40"/>
<rect class="band shaded" data-step="22" x="0" y="882" width="950" height="40"/>
<rect class="band" data-step="23" x="0" y="922" width="950" height="40"/>
<rect class="band shaded" data-step="24" x="0" y="962" width="950" height="40"/>
<rect class="band" data-step="25" x="0" y="1002" width="950" height="40"/>
<rect class="band shaded" data-step="26" x="0" y="1042" width="950" height="40"/>
</g>
<line class="lifeline" data-role="coordinator" x1="140" y1="34" x2="140" y2="53"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="71" x2="140" y2="213"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="231" x2="140" y2="1013"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="1031" x2="140" y2="1053"/>
<line class="lifeline" data-role="coordinator" x1="140" y1="1071" x2="140" y2="1082"/>
<line class="lifeline own" data-role="site" x1="318" y1="34" x2="318" y2="133"/>
<line class="lifeline own" data-role="site" x1="318" y1="151" x2="318" y2="293"/>
<line class="lifeline own" data-role="site" x1="318" y1="311" x2="318" y2="333"/>
<line class="lifeline own" data-role="site" x1="318" y1="351" x2="318" y2="373"/>
<line class="lifeline own" data-role="site" x1="318" y1="391" x2="318" y2="413"/>
<line class="lifeline own" data-role="site" x1="318" y1="431" x2="318" y2="453"/>
<line class="lifeline own" data-role="site" x1="318" y1="471" x2="318" y2="613"/>
<line class="lifeline own" data-role="site" x1="318" y1="631" x2="318" y2="933"/>
<line class="lifeline own" data-role="site" x1="318" y1="951" x2="318" y2="1082"/>
<line class="lifeline" data-role="link" x1="496" y1="34" x2="496" y2="133"/>
<line class="lifeline" data-role="link" x1="496" y1="151" x2="496" y2="533"/>
<line class="lifeline" data-role="link" x1="496" y1="551" x2="496" y2="647"/>
<line class="lifeline" data-role="link" x1="496" y1="677" x2="496" y2="933"/>
<line class="lifeline" data-role="link" x1="496" y1="951" x2="496" y2="1082"/>
<line class="lifeline" data-role="merge" x1="674" y1="34" x2="674" y2="133"/>
<line class="lifeline" data-role="merge" x1="674" y1="151" x2="674" y2="693"/>
<line class="lifeline" data-role="merge" x1="674" y1="711" x2="674" y2="933"/>
<line class="lifeline" data-role="merge" x1="674" y1="951" x2="674" y2="1082"/>
<line class="lifeline" data-role="recipient" x1="852" y1="34" x2="852" y2="133"/>
<line class="lifeline" data-role="recipient" x1="852" y1="151" x2="852" y2="773"/>
<line class="lifeline" data-role="recipient" x1="852" y1="791" x2="852" y2="813"/>
<line class="lifeline" data-role="recipient" x1="852" y1="831" x2="852" y2="933"/>
<line class="lifeline" data-role="recipient" x1="852" y1="951" x2="852" y2="1082"/>
<g class="row faded" data-step="1">
<text class="number" x="28" y="66">1</text>
<g class="pill command" data-role="coordinator"><rect x="95.7" y="53" width="88.6" height="18" rx="9"/><text x="140" y="66">pprl invite</text></g>
</g>
<g class="row" data-step="2">
<text class="number" x="28" y="106">2</text>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><line x1="144" y1="87" x2="838" y2="87"/><polygon points="848,87 838,82.5 838,91.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><line x1="144" y1="97" x2="660" y2="97"/><polygon points="670,97 660,92.5 660,101.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><line x1="144" y1="107" x2="482" y2="107"/><polygon points="492,107 482,102.5 482,111.5"/></g>
<g class="arrow email" data-from="coordinator" data-to="site"><line x1="144" y1="117" x2="304" y2="117"/><polygon points="314,117 304,112.5 304,121.5"/></g>
<rect class="label-back shaded" x="150" y="84" width="142" height="36"/>
<text class="label" x="221" y="106">Invitation and guide</text>
</g>
<g class="row" data-step="3">
<text class="number" x="28" y="146">3</text>
<g class="pill command" data-role="site"><rect x="280.3" y="133" width="75.4" height="18" rx="9"/><text x="318" y="146">pprl init</text></g>
<g class="pill command faded" data-role="link"><rect x="458.3" y="133" width="75.4" height="18" rx="9"/><text x="496" y="146">pprl init</text></g>
<g class="pill command faded" data-role="merge"><rect x="636.3" y="133" width="75.4" height="18" rx="9"/><text x="674" y="146">pprl init</text></g>
<g class="pill command faded" data-role="recipient"><rect x="814.3" y="133" width="75.4" height="18" rx="9"/><text x="852" y="146">pprl init</text></g>
</g>
<g class="row" data-step="4">
<text class="number" x="28" y="186">4</text>
<g class="arrow email" data-from="site" data-to="coordinator"><line x1="314" y1="167" x2="154" y2="167"/><polygon points="144,167 154,162.5 154,171.5"/></g>
<g class="arrow email faded" data-from="link" data-to="coordinator"><line x1="492" y1="177" x2="154" y2="177"/><polygon points="144,177 154,172.5 154,181.5"/></g>
<g class="arrow email faded" data-from="merge" data-to="coordinator"><line x1="670" y1="187" x2="154" y2="187"/><polygon points="144,187 154,182.5 154,191.5"/></g>
<g class="arrow email faded" data-from="recipient" data-to="coordinator"><line x1="848" y1="197" x2="154" y2="197"/><polygon points="144,197 154,192.5 154,201.5"/></g>
<rect class="label-back shaded" x="232" y="164" width="76" height="36"/>
<text class="label" x="270" y="186">Public key</text>
</g>
<g class="row faded" data-step="5">
<text class="number" x="28" y="226">5</text>
<g class="pill command" data-role="coordinator"><rect x="92.4" y="213" width="95.2" height="18" rx="9"/><text x="140" y="226">pprl bundles</text></g>
</g>
<g class="row" data-step="6">
<text class="number" x="28" y="266">6</text>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><line x1="144" y1="247" x2="838" y2="247"/><polygon points="848,247 838,242.5 838,251.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><line x1="144" y1="257" x2="660" y2="257"/><polygon points="670,257 660,252.5 660,261.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><line x1="144" y1="267" x2="482" y2="267"/><polygon points="492,267 482,262.5 482,271.5"/></g>
<g class="arrow email" data-from="coordinator" data-to="site"><line x1="144" y1="277" x2="304" y2="277"/><polygon points="314,277 304,272.5 304,281.5"/></g>
<rect class="label-back shaded" x="150" y="244" width="49.6" height="36"/>
<text class="label" x="174.8" y="266">Bundle</text>
</g>
<g class="row" data-step="7">
<text class="number" x="28" y="306">7</text>
<g class="pill action" data-role="site"><rect x="267.1" y="293" width="101.8" height="18" rx="9"/><text x="318" y="306">Export tables</text></g>
</g>
<g class="row" data-step="8">
<text class="number" x="28" y="346">8</text>
<g class="pill command" data-role="site"><rect x="273.7" y="333" width="88.6" height="18" rx="9"/><text x="318" y="346">pprl select</text></g>
</g>
<g class="row" data-step="9">
<text class="number" x="28" y="386">9</text>
<g class="pill action" data-role="site"><rect x="250.6" y="373" width="134.8" height="18" rx="9"/><text x="318" y="386">Export identifiers</text></g>
</g>
<g class="row" data-step="10">
<text class="number" x="28" y="426">10</text>
<g class="pill command" data-role="site"><rect x="277" y="413" width="82" height="18" rx="9"/><text x="318" y="426">pprl clean</text></g>
</g>
<g class="row" data-step="11">
<text class="number" x="28" y="466">11</text>
<g class="pill command" data-role="site"><rect x="280.3" y="453" width="75.4" height="18" rx="9"/><text x="318" y="466">pprl hash</text></g>
</g>
<g class="row" data-step="12">
<text class="number" x="28" y="506">12</text>
<g class="arrow channel" data-from="site" data-to="link"><polygon points="326,487 475,487 475,482 488,502 475,522 475,517 326,517"/><text class="label" x="400.5" y="506">Hash file</text></g>
</g>
<g class="row faded" data-step="13">
<text class="number" x="28" y="546">13</text>
<g class="pill command" data-role="link"><rect x="458.3" y="533" width="75.4" height="18" rx="9"/><text x="496" y="546">pprl link</text></g>
</g>
<g class="row" data-step="14">
<text class="number" x="28" y="586">14</text>
<g class="arrow channel" data-from="link" data-to="site"><polygon points="488,567 339,567 339,562 326,582 339,602 339,597 488,597"/><text class="label" x="413.5" y="586">Linkage file</text></g>
</g>
<g class="row" data-step="15">
<text class="number" x="28" y="626">15</text>
<g class="pill command" data-role="site"><rect x="280.3" y="613" width="75.4" height="18" rx="9"/><text x="318" y="626">pprl pack</text></g>
</g>
<g class="row" data-step="16">
<text class="number" x="28" y="666">16</text>
<g class="arrow channel" data-from="site" data-to="merge"><polygon points="326,647 653,647 653,642 666,662 653,682 653,677 326,677"/><text class="label" x="489.5" y="666">Tables file</text></g>
</g>
<g class="row faded" data-step="17">
<text class="number" x="28" y="706">17</text>
<g class="pill command" data-role="merge"><rect x="633" y="693" width="82" height="18" rx="9"/><text x="674" y="706">pprl merge</text></g>
</g>
<g class="row faded" data-step="18">
<text class="number" x="28" y="746">18</text>
<g class="arrow channel" data-from="merge" data-to="recipient"><polygon points="682,727 831,727 831,722 844,742 831,762 831,757 682,757"/><text class="label" x="756.5" y="746">Merge file</text></g>
</g>
<g class="row faded" data-step="19">
<text class="number" x="28" y="786">19</text>
<g class="pill command" data-role="recipient"><rect x="807.7" y="773" width="88.6" height="18" rx="9"/><text x="852" y="786">pprl unpack</text></g>
</g>
<g class="row faded" data-step="20">
<text class="number" x="28" y="826">20</text>
<g class="pill action" data-role="recipient"><rect x="764.8" y="813" width="174.4" height="18" rx="9"/><text x="852" y="826">Move to approved storage</text></g>
</g>
<g class="row faded" data-step="21">
<text class="number" x="28" y="866">21</text>
<g class="arrow email" data-from="recipient" data-to="coordinator"><line x1="848" y1="862" x2="154" y2="862"/><polygon points="144,862 154,857.5 154,866.5"/></g>
<rect class="label-back" x="752.8" y="859" width="89.2" height="6"/>
<text class="label" x="797.4" y="866">Confirmation</text>
</g>
<g class="row" data-step="22">
<text class="number" x="28" y="906">22</text>
<g class="arrow email faded" data-from="coordinator" data-to="recipient"><line x1="144" y1="887" x2="838" y2="887"/><polygon points="848,887 838,882.5 838,891.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="merge"><line x1="144" y1="897" x2="660" y2="897"/><polygon points="670,897 660,892.5 660,901.5"/></g>
<g class="arrow email faded" data-from="coordinator" data-to="link"><line x1="144" y1="907" x2="482" y2="907"/><polygon points="492,907 482,902.5 482,911.5"/></g>
<g class="arrow email" data-from="coordinator" data-to="site"><line x1="144" y1="917" x2="304" y2="917"/><polygon points="314,917 304,912.5 304,921.5"/></g>
<rect class="label-back shaded" x="150" y="884" width="122.2" height="36"/>
<text class="label" x="211.1" y="906">Signal to wrap up</text>
</g>
<g class="row" data-step="23">
<text class="number" x="28" y="946">23</text>
<g class="pill command" data-role="site"><rect x="270.4" y="933" width="95.2" height="18" rx="9"/><text x="318" y="946">pprl destroy</text></g>
<g class="pill command faded" data-role="link"><rect x="448.4" y="933" width="95.2" height="18" rx="9"/><text x="496" y="946">pprl destroy</text></g>
<g class="pill command faded" data-role="merge"><rect x="626.4" y="933" width="95.2" height="18" rx="9"/><text x="674" y="946">pprl destroy</text></g>
<g class="pill command faded" data-role="recipient"><rect x="804.4" y="933" width="95.2" height="18" rx="9"/><text x="852" y="946">pprl destroy</text></g>
</g>
<g class="row" data-step="24">
<text class="number" x="28" y="986">24</text>
<g class="arrow email" data-from="site" data-to="coordinator"><line x1="314" y1="967" x2="154" y2="967"/><polygon points="144,967 154,962.5 154,971.5"/></g>
<g class="arrow email faded" data-from="link" data-to="coordinator"><line x1="492" y1="977" x2="154" y2="977"/><polygon points="144,977 154,972.5 154,981.5"/></g>
<g class="arrow email faded" data-from="merge" data-to="coordinator"><line x1="670" y1="987" x2="154" y2="987"/><polygon points="144,987 154,982.5 154,991.5"/></g>
<g class="arrow email faded" data-from="recipient" data-to="coordinator"><line x1="848" y1="997" x2="154" y2="997"/><polygon points="144,997 154,992.5 154,1001.5"/></g>
<rect class="label-back shaded" x="251.8" y="964" width="56.2" height="36"/>
<text class="label" x="279.9" y="986">Receipt</text>
</g>
<g class="row faded" data-step="25">
<text class="number" x="28" y="1026">25</text>
<g class="pill command" data-role="coordinator"><rect x="95.7" y="1013" width="88.6" height="18" rx="9"/><text x="140" y="1026">pprl report</text></g>
</g>
<g class="row faded" data-step="26">
<text class="number" x="28" y="1066">26</text>
<g class="pill command" data-role="coordinator"><rect x="92.4" y="1053" width="95.2" height="18" rx="9"/><text x="140" y="1066">pprl destroy</text></g>
</g>
<g class="key">
<g class="arrow channel"><polygon points="40,1097 59,1097 59,1092 72,1102 59,1112 59,1107 40,1107"/></g>
<text x="80" y="1106">Secure channel</text>
<g class="arrow email"><line x1="190" y1="1102" x2="212" y2="1102"/><polygon points="222,1102 212,1097.5 212,1106.5"/></g>
<text x="230" y="1106">Encrypted email</text>
<g class="pill command"><rect x="345" y="1095" width="28" height="14" rx="7"/></g>
<text x="381" y="1106">pprl command</text>
<g class="pill action"><rect x="485" y="1095" width="28" height="14" rx="7"/></g>
<text x="521" y="1106">Other action</text>
</g>
</svg>
```.text)

#pagebreak(weak: true)

Write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]) if anything is unclear. To troubleshoot an issue, you can send Jo Example your #file("site_a.log"); by encrypted email.

#note[
- Send files only when this guide says to, and only to the person it names.
- Save each file you receive in your workspace. However, if you receive an unexpected file, delete it and notify the coordinator.
- Don't open, rename, move or copy files in your workspace, unless this guide says to. To inspect a file, run #ic("pprl inspect") on it.
- Don't keep any files after the project ends, unless this guide says to.
]

== #step[A.] Install uv

uv is used to install Python and any required packages. Use one of the methods on the installation page, #link("https://docs.astral.sh/uv/getting-started/installation/").
If you encounter any issue, write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).

== #step[B.] Install pprl-kit 5.0.0

#cmd("uv tool install --compile-bytecode pprl-kit==5.0.0")

In a new terminal, run #ic("uv tool update-shell").

== #step[C.] Create your workspace #pprl-step[(PPRL steps 2 and 3)]

Create a new, empty folder in a location that is not covered by search indexing, cloud sync, or backups. Your hard drive must be encrypted.

Save your invitation, #file("site_a.invitation.pprl");, in the folder, open a terminal there, and run:

#cmd("pprl init")

Run every later command in this folder.

== #step[D.] Get your bundle #pprl-step[(PPRL steps 4 and 6)]

Send your public key, #file("outbox/coordinator/site_a.public_key.pprl");, to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]) by encrypted email. Save the bundle Jo Example sends back, #file("site_a.bundle.pprl");, in your workspace.

== #step[E.] Export your tables #pprl-step[(PPRL step 7)]

Prepare a script that writes a CSV for each table below to #file("tables/"); in your workspace. These files are permanently deleted at the end of the project (step N).

- #file("tables/scores.csv");: the columns #code("person_id"); and #code("score");; one row for each #code("person_id");. Only rows where #code("score"); is not empty are kept. #code("score"); must be a number.

Name each column exactly as above. Other columns are ignored.

Leave an unknown value empty, except in a column that identifies a row.

== #step[F.] Select the study's rows #pprl-step[(PPRL step 8)]

#cmd("pprl select")

If it reports any critical issues, fix them in your script, then rerun your script and #ic("pprl select") until all are resolved.

== #step[G.] Export your patient file #pprl-step[(PPRL step 9)]

Prepare a script that exports your patients, from the same records as your tables, to a secure place outside your workspace, then copies the export to #file("patients.csv"); in your workspace. The copy is permanently deleted at the end of the project (step N).

Name each column below exactly as it is here. Other columns are ignored.

#table(
  columns: 2,
  table.header([Column], [What it holds]),
  [#code("person_id");], [Your own id for the patient, written exactly as in your tables. Never empty, and on one row only.],
  [#code("name");], [As your records have it. Empty if unknown.],
  [#code("city");], [As your records have it. Empty if unknown.],
  [#code("state");], [2 capital letters, such as MA. Empty if unknown.],
  [#code("zip");], [5 digits only, with any leading zeros, such as 02111. Empty if unknown.],
  [#code("dob");], [yyyy\-mm\-dd, such as 1990\-03\-15, without a time. Empty if unknown.],
)

== #step[H.] Clean your patient file #pprl-step[(PPRL step 10)]

#cmd("pprl clean")

If it reports any critical issues, fix them in your script, delete #file("site_a.clean.pprl"); (if it was written), then rerun your script and #ic("pprl clean") until all are resolved.

== #step[I.] Hash your patients #pprl-step[(PPRL step 11)]

#cmd("pprl hash")

== #step[J.] Send your hashes #pprl-step[(PPRL step 12)]

Send #file("outbox/link/site_a.hashes.pprl"); to Lee Example (#link("mailto:lee@example.org")[lee\@example.org]) over your secure channel, and keep it in #file("outbox/");. Don't run #ic("pprl clean") again.

== #step[K.] Save your linkage file #pprl-step[(PPRL step 14)]

Save the linkage file Lee Example (#link("mailto:lee@example.org")[lee\@example.org]) sends, #file("site_a.linkage.pprl");, in your workspace.

== #step[L.] Pack your tables #pprl-step[(PPRL step 15)]

#cmd("pprl pack")

== #step[M.] Send your tables #pprl-step[(PPRL step 16)]

Send #file("outbox/merge/site_a.tables.pprl"); to Max Example (#link("mailto:max@example.org")[max\@example.org]) over your secure channel.

== #step[N.] At the end of the project #pprl-step[(PPRL steps 22 to 24)]

When Jo Example says that the process is complete, delete any files you shared or received, then run:

#cmd("pprl destroy")

This deletes every file in your workspace and writes a receipt, #file("outbox/coordinator/site_a.receipt.txt");.

Send your receipt to Jo Example by encrypted email.

== #step[O.] Uninstall pprl-kit

#cmd("uv tool uninstall pprl-kit")

== #step[P.] Remove uv (optional)

Follow uv's own instructions: #link("https://docs.astral.sh/uv/getting-started/installation/#uninstallation")


#generated-by[This guide was generated at 2026\-11\-16 08:30:00 UTC\-05:00 for Example project by pprl invite, for pprl-kit 5.0.0. If anything in it does not match what pprl shows you, stop.
Write to Jo Example (#link("mailto:jo@example.org")[jo\@example.org]).]
