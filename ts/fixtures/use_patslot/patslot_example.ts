import { patslot } from 'mumulib'

window.onload = async () => {
  const node = await patslot.clone_pat('person', {
    name: 'Jane Smith',
    age: 12,
    color: 'color: blue',
  })

  document.body.appendChild(node)
}
