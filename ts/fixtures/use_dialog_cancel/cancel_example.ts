import { state, dialog } from 'mumulib'
import type { FormArgs } from 'mumulib'

class MyObject {
  my_method(args: FormArgs) {
    const node = document.createElement('div')
    node.className = 'output'
    node.textContent = 'saved ' + args.name
    document.body.appendChild(node)
  }
}

state.onstate(async (new_state) => {
  document.body.dataset.selected = new_state.selected ?? ''
})

state.set_state({ my_object: new MyObject() })

document.getElementById('open')?.addEventListener('click', () => {
  dialog.do_dialog('my_dialog', 'this.my_object', (el) => el)
})
