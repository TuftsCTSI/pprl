#set document(title: [$project: guide for $role_title], author: "pprl")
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

= $project: guide for $role_title

#text(fill: muted)[pprl-kit $release. Questions: $contact.]

#line(length: 100%, stroke: 0.5pt + luma(200))

$body

#generated-by[This guide was generated at $generated for $project by pprl guides, for pprl-kit $release. If anything in it does not match what pprl shows you, stop, and write to $contact.]
