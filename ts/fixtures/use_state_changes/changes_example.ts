import { state } from 'mumulib'

function log(text: string) {
  const node = document.createElement('div')
  node.className = 'output'
  node.textContent = text
  document.body.appendChild(node)
}

state.onstate(async (new_state) => {
  if (new_state.boom) {
    throw new Error('boom')
  }
  log('Got state ' + JSON.stringify(new_state))
})

document.getElementById('run')?.addEventListener('click', async () => {
  await state.set_state({ a: 1 })
  await state.set_state({ a: undefined })
  try {
    await state.set_state({ boom: true })
  } catch (error) {
    log('threw ' + (error as Error).message)
  }
  await state.set_state({ boom: undefined, b: 2 })
})
