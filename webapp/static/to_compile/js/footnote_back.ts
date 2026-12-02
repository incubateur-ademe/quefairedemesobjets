// A footnote's back link targets a call that may sit in an accordion: a closed
// one must open before the call can take the focus.
type DsfrApi = (element: Element) => { collapse: { disclose: () => void } }

const MAX_FRAMES_TO_WAIT = 120

// The call keeps sliding until the accordion's opening transition ends.
function focusWhenSettled(
  target: HTMLElement,
  collapse: Element,
  previousTop = NaN,
  framesLeft = MAX_FRAMES_TO_WAIT,
) {
  const top = target.getBoundingClientRect().top
  const isExpanded = collapse.matches(".fr-collapse--expanded:not(.fr-collapsing)")
  if ((isExpanded && top === previousTop) || framesLeft === 0) {
    target.focus()
    target.scrollIntoView({ block: "center" })
    return
  }
  requestAnimationFrame(() => focusWhenSettled(target, collapse, top, framesLeft - 1))
}

document.addEventListener("click", (event) => {
  if (!(event.target instanceof Element)) return
  const link = event.target.closest<HTMLAnchorElement>('a[href^="#appel-note-"]')
  const target = link && document.getElementById(link.hash.slice(1))
  const collapse = target?.closest(".fr-collapse")
  const dsfr = (window as unknown as { dsfr?: DsfrApi }).dsfr
  if (!target || !collapse || !dsfr) return

  event.preventDefault()
  if (!collapse.matches(".fr-collapse--expanded")) dsfr(collapse).collapse.disclose()
  focusWhenSettled(target, collapse)
})

export {}
