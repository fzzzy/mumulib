import { state } from 'mumulib'

state.debug(true)
state.set_state({ title: 'first', selected: 'person', person: { name: 'Ada' } })

document.getElementById('quiet')?.addEventListener('click', () => {
  state.debug(false)
})

document.getElementById('late')?.addEventListener('click', () => {
  state.onstate(async (new_state) => {
    const node = document.createElement('div')
    node.className = 'output'
    node.textContent = 'Late state ' + JSON.stringify(new_state)
    document.body.appendChild(node)
  })
})
