import { patslot } from 'mumulib'

window.onload = async () => {
  const a = await patslot.clone_pat('cloneme', { hello: 'Hello World' })
  const b = await patslot.clone_pat('cloneme', { hello: 'Bonjour Monde' })
  console.log(a, b)

  await patslot.fill_body({ main: [a, b] })
}
