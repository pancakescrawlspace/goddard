// sj-style.typ - the look of The Way of Saint James (Hispanic Notes & Monographs,
// Putnam / Knickerbocker Press, 1920), for the line-for-line typesetting that
// sj_typeset.py writes. All settings are at the top.
//
// Every page of the book is one page here, with the frame of the original: an
// outer box, the running head and folio above, "HISPANIC NOTES" / "AND
// MONOGRAPHS" and the volume number below, and a margin column on the outer
// side for the side notes. Each printed line is one line here, placed at the
// height it has in the scan, justified, centred or set flush as there.

// ---------------------------------------------------------------- settings
#let font = "TeX Gyre Schola"       // New Century Schoolbook; the book is set in a Century
#let body-size = 8.6pt              // the measure of the book holds the same words per line
#let side-size = 6.4pt              // side notes
#let head-size = 9.6pt              // running head, letterspaced capitals
#let foot-size = 9.6pt
#let rule-w = 0.6pt                 // the frame
#let px = 0.0635mm                  // one pixel of the 400 dpi scans

// the frame, measured on the scans (pixels at 400 dpi)
#let box-w = 1176 * px
#let box-h = 1962 * px
#let head-h = 152 * px              // the running-head cell
#let foot-h = 142 * px
#let col-w = 221 * px               // the margin column
#let m-inner = 10mm                 // page margins around the frame
#let m-outer = 12mm
#let m-top = 9mm
#let m-bottom = 20mm

#let page-w = box-w + m-inner + m-outer
#let page-h = box-h + m-top + m-bottom

// ---------------------------------------------------------------- text
#let base-text(body) = {
  set text(font: font, size: body-size, number-type: "old-style", lang: "en",
           hyphenate: false, top-edge: "baseline", bottom-edge: "baseline")
  set par(justification-limits: (spacing: (min: 70%, max: 300%), tracking: (min: -0.015em, max: 0.04em)))
  body
}

// One printed line. y: baseline from the top of the text area, x: left end,
// w: width it spans in the scan, a: "j" justified, "l" flush left at x,
// "c" centred in the column, "r" flush right at x + w; s: size factor.
#let L(y, x, w, a, s, body) = place(top + left, dy: y, context {
  let sz = body-size * s
  let b = text(size: sz, body)
  let nat = measure(b).width
  if a == "j" {
    if nat > w {
      move(dx: x, box(width: w, scale(x: w / nat * 100%, origin: left, reflow: true, b)))
    } else {
      move(dx: x, box(width: w, par(justify: true, b + linebreak(justify: true))))
    }
  } else if a == "c" {
    box(width: 100%, align(center, b))
  } else if a == "r" {
    move(dx: x + w - nat, b)
  } else {
    move(dx: x, b)
  }
})

// a line of a table of contents: the entry at x, dot leaders, the page number
// flush right at x + w (or, without dots, the two ends of a line of headings)
#let LD(y, x, w, s, entry, page, dots: true) = place(top + left, dy: y, dx: x,
  box(width: w, text(size: body-size * s, {
    entry
    if dots { box(width: 1fr, pad(left: 0.6em, right: 0.4em, repeat(gap: 1.7em, justify: false)[.])) }
    else { h(1fr) }
    page
  })))

// a side note line, in the margin column
#let S(y, x, body) = place(top + left, dy: y, dx: x, text(size: side-size, body))

// ---------------------------------------------------------------- the page
#let roman = ("", "I", "II", "III")

#let spaced(s) = text(tracking: 0.24em, upper(s))

// side: "verso" (margin column left) or "recto" (right)
// foot: "Hispanic Notes" or "And Monographs" (mostly by the side, not always);
// the numeral beside it is that of the series (Peninsular Series I), in all volumes
#let sj-page(folio: none, head: "", side: "recto", foot: "", series: "I", body, margin: none) = {
  let marg-x = if side == "verso" { 0pt } else { box-w - col-w }
  let text-x = if side == "verso" { col-w } else { 0pt }
  let text-w = box-w - col-w
  page(width: page-w, height: page-h,
       margin: (top: m-top, bottom: m-bottom,
                left: if side == "verso" { m-outer } else { m-inner },
                right: if side == "verso" { m-inner } else { m-outer }))[
    #base-text[
      #box(width: box-w, height: box-h, stroke: rule-w, {
        // rules
        place(top + left, dy: head-h, line(length: box-w, stroke: rule-w))
        place(top + left, dy: box-h - foot-h, line(length: box-w, stroke: rule-w))
        place(top + left, dx: marg-x + (if side == "verso" { col-w } else { 0pt }),
              line(length: box-h, angle: 90deg, stroke: rule-w))
        // head
        place(top + left, dx: text-x, box(width: text-w, height: head-h,
              align(center + horizon, text(size: head-size, top-edge: "cap-height", spaced(head)))))
        if folio != none {
          place(top + left, dx: marg-x, box(width: col-w, height: head-h,
                align(center + horizon, text(size: head-size + 0.6pt, top-edge: "cap-height", folio))))
        }
        // foot
        place(top + left, dx: text-x, dy: box-h - foot-h, box(width: text-w, height: foot-h,
              align(center + horizon, text(size: foot-size, top-edge: "cap-height",
                spaced(if foot != "" { foot } else if side == "verso" { "Hispanic Notes" } else { "And Monographs" })))))
        place(top + left, dx: marg-x, dy: box-h - foot-h, box(width: col-w, height: foot-h,
              align(center + horizon, text(size: foot-size + 0.6pt, top-edge: "cap-height", series))))
        // text column and margin column
        place(top + left, dx: text-x, dy: head-h, box(width: text-w, height: box-h - head-h - foot-h, body))
        if margin != none {
          place(top + left, dx: marg-x, dy: head-h, box(width: col-w, height: box-h - head-h - foot-h, margin))
        }
      })
    ]
  ]
}

// ---------------------------------------------------------------- pages without the frame
// Title pages, captions and the like: lines where they stand on the scan page.
// The scan page (scan-w x scan-h pixels) is centred on the page.
#let free-scale(scan-w, scan-h) = calc.min(page-w / scan-w, page-h / scan-h)

// a free line: y baseline, x left end (none: centred on the page), s size factor
#let F(y, x, s, body) = place(top + left, dy: y, {
  let b = text(size: body-size * s, body)
  if x == none { box(width: 100%, align(center, b)) } else { move(dx: x, b) }
})

#let sj-free-page(scan-w: 0pt, scan-h: 0pt, body) = {
  let k = free-scale(scan-w, scan-h)
  page(width: page-w, height: page-h, margin: 0pt, base-text(
    place(top + left, dx: (page-w - scan-w * k) / 2, dy: (page-h - scan-h * k) / 2,
      box(width: scan-w, height: scan-h, scale(k * 100%, origin: top + left, reflow: false,
        box(width: scan-w, height: scan-h, body))))))
}

// a plate: the picture where it is on the scan page, with its caption below it
// or, on a sideways plate (rot), running up its right side
#let caption-size = 8pt
#let sj-plate(scan-w: 0pt, scan-h: 0pt, img, x: 0pt, y: 0pt, w: 0pt, h: 0pt, rot: false,
              caption: none, body) = {
  sj-free-page(scan-w: scan-w, scan-h: scan-h, {
    place(top + left, dx: x, dy: y, box(width: w, height: h, {
      set image(width: w, height: h, fit: "contain")
      img
    }))
    if caption != none {
      // ordinary line boxes here: the caption is a block, not lines placed one by one
      set text(size: caption-size, top-edge: "cap-height", bottom-edge: "baseline")
      set par(leading: 4.2pt, spacing: 4.2pt)
      if rot {
        place(top + left, dx: x + w + 95 * px, dy: y, box(height: h, align(horizon,
          rotate(-90deg, reflow: true, box(width: h, align(center, caption))))))
      } else {
        place(top + left, dx: x - 200 * px, dy: y + h + 50 * px,
              box(width: w + 400 * px, align(center, caption)))
      }
    }
    body
  })
}

// caption parts: a credit set small above the caption, flush with the picture's
// left edge; a key of numbered items
#let credit(w, body) = box(width: w, align(left, text(size: 6.4pt, body)))
#let key(..rows) = grid(columns: 2, column-gutter: 0.8em, row-gutter: 4.2pt, align: (right, left),
                        ..rows.pos())

#let sj-blank() = page(width: page-w, height: page-h, [])

// ---------------------------------------------------------------- the index
// Two columns with a rule between them; lines placed as in the scan.
#let index-size = 7.4pt
#let I(y, x, s, body) = place(top + left, dy: y, dx: x, text(size: index-size * s, body))

// the head of an index page: folio left or right, INDEX letterspaced, centred on cx
#let IH(y, cx, x0, x1, left-folio, right-folio) = {
  place(top + left, dy: y, dx: cx - 500 * px, box(width: 1000 * px, align(center,
        text(size: head-size, tracking: 0.3em, "INDEX"))))
  if left-folio != "" { place(top + left, dy: y, dx: x0, text(size: head-size + 0.6pt, left-folio)) }
  if right-folio != "" {
    place(top + left, dy: y, dx: x1 - 300 * px, box(width: 300 * px, align(right, text(size: head-size + 0.6pt, right-folio))))
  }
}

#let sj-index-page(scan-w: 0pt, scan-h: 0pt, rule: (), body) = {
  sj-free-page(scan-w: scan-w, scan-h: scan-h, {
    place(top + left, dx: rule.at(0), dy: rule.at(1), line(length: rule.at(3) - rule.at(1), angle: 90deg, stroke: rule-w))
    body
  })
}

// ---------------------------------------------------------------- front matter, set by hand
// Positions in pixels of volume I's scans, which are alike in all three volumes.

// a line centred on cx, baseline at y
#let C(y, cx, body) = place(top + left, dy: y, dx: cx - 1000 * px, box(width: 2000 * px, align(center, body)))
// a line spread over x0..x1 by letterspacing, baseline at y
#let spread(y, x0, x1, s, ..args) = place(top + left, dy: y, dx: x0, context {
  let n = measure(text(..args, s)).width
  let k = s.clusters().len()
  text(..args, tracking: if k > 1 { (x1 - x0 - n) / (k - 1) } else { 0pt }, s)
})

// the endpapers: the frame with a word above and below, an engraving between
#let sj-endpaper(head: "", foot: "", side: "recto", img) = page(width: page-w, height: page-h,
    margin: (top: m-top, bottom: m-bottom,
             left: if side == "verso" { m-outer } else { m-inner },
             right: if side == "verso" { m-inner } else { m-outer }), base-text(
  box(width: box-w, height: box-h, stroke: rule-w, {
    place(top + left, dy: head-h, line(length: box-w, stroke: rule-w))
    place(top + left, dy: box-h - foot-h, line(length: box-w, stroke: rule-w))
    place(top + left, box(width: box-w, height: head-h, align(center + horizon,
          text(size: head-size, top-edge: "cap-height", spaced(head)))))
    place(top + left, dy: box-h - foot-h, box(width: box-w, height: foot-h, align(center + horizon,
          text(size: head-size, top-edge: "cap-height", spaced(foot)))))
    place(top + left, dy: head-h, box(width: box-w, height: box-h - head-h - foot-h,
          align(center + horizon, img)))
  })))

// the series half-title
#let sj-series(vol: 1) = sj-free-page(scan-w: 1456 * px, scan-h: 2399 * px, {
  spread(267 * px, 314 * px, 1103 * px, "HISPANIC", size: 25pt)
  spread(359 * px, 309 * px, 1106 * px, "NOTES & MONOGRAPHS", size: 11pt)
  spread(491 * px, 311 * px, 1104 * px, "ESSAYS, STUDIES, AND BRIEF", size: 6.6pt, weight: "bold")
  spread(556 * px, 311 * px, 1106 * px, "BIOGRAPHIES ISSUED BY THE", size: 6.6pt, weight: "bold")
  spread(621 * px, 313 * px, 1107 * px, "HISPANIC SOCIETY OF AMERICA", size: 6.6pt, weight: "bold")
  C(797 * px, 709 * px, text(size: 8.2pt, weight: "bold", style: "italic", tracking: 0.02em, "PENINSULAR SERIES"))
  C(898 * px, 713 * px, text(size: 9pt, weight: "bold", "I"))
})

// the title page
#let sj-title(vol: 1, seal: none) = sj-free-page(scan-w: 1456 * px, scan-h: 2399 * px, {
  let cx = 698 * px
  C(242 * px, cx, text(size: 19.5pt, "THE WAY OF"))
  C(397 * px, cx, text(size: 19.5pt, "SAINT JAMES"))
  C(568 * px, cx, text(size: 7pt, weight: "bold", "By"))
  C(628 * px, cx, text(size: 8.3pt, weight: "bold", "GEORGIANA GODDARD KING, M. A."))
  C(685 * px, cx, text(size: 7.2pt, "Professor of the History of Art, Bryn Mawr"))
  C(729 * px, cx, text(size: 7.2pt, "College; Member the Hispanic Society"))
  C(773 * px, cx, text(size: 7.2pt, "of America"))
  C(1028 * px, cx, text(size: 11.5pt, "In Three Volumes"))
  C(1138 * px, cx, text(size: 9.2pt, weight: "bold", style: "italic", "Volume " + roman.at(vol)))
  C(1215 * px, cx, text(size: 9.2pt, weight: "bold", style: "italic", "Illustrated"))
  if seal != none { place(top + left, dx: cx - 130 * px, dy: 1338 * px, seal) }
  C(1982 * px, cx, text(size: 8.2pt, weight: "bold", "G. P. PUTNAM’S SONS"))
  spread(2040 * px, 428 * px, 996 * px, "NEW YORK AND LONDON", size: 6.6pt, weight: "bold")
  C(2098 * px, cx, text(size: 8.5pt, weight: "bold", "1920"))
})

// the back of the title page
#let sj-copyright(imprint: none) = sj-free-page(scan-w: 1456 * px, scan-h: 2399 * px, {
  let cx = 817 * px
  C(1069 * px, cx, text(size: 7.4pt, tracking: 0.06em, smallcaps[Copyright, 1920, by]))
  C(1122 * px, cx, text(size: 6.8pt, tracking: 0.1em, "THE HISPANIC SOCIETY OF AMERICA"))
  if imprint != none { place(top + left, dx: 493 * px, dy: 2097 * px, imprint) }
})

