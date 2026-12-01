import { state, sync } from 'mumulib'

const shown = document.querySelector<HTMLPreElement>('#doc')!
const errors = document.querySelector<HTMLParagraphElement>('#errors')!

const exact = document.querySelector<HTMLPreElement>('#exact')!

await state.onstate(async (current) => {
  if (current.doc !== undefined) shown.textContent = JSON.stringify(current.doc)
  if (current.exact !== undefined)
    exact.textContent = JSON.stringify(current.exact)
})

const refused = async (bound: Promise<void>) => {
  try {
    await bound
  } catch (error) {
    errors.textContent += `${(error as Error).message}; `
  }
}

await refused(sync.bind('', '/docs/a'))
await refused(sync.bind('index', '/docs/'))
await refused(sync.bind('missing', '/docs/missing'))
await sync.bind('doc', '/docs/a.json')
await sync.bind('exact', '/docs/e', { exact: true })
document.body.dataset.bound = 'true'
