import { patslot } from 'mumulib'

window.onload = async () => {
  try {
    const a = await patslot.clone_pat('cloneme', { hello: 'Hello World' })
    const b = await patslot.clone_pat('cloneme', { hello: 'Bonjour Monde' })

    console.log('Cloned pattern a:', a)
    console.log('Cloned pattern b:', b)

    await patslot.fill_body({ main: [a, b] })

    const result = document.getElementById('result')
    if (result) {
      result.innerHTML =
        '<p>✅ Test completed! Check the main div above for the results.</p>'
    }
  } catch (error) {
    console.error('Error:', error)
    const result = document.getElementById('result')
    if (result) {
      const message = error instanceof Error ? error.message : String(error)
      result.innerHTML = `<p>❌ Error: ${message}</p>`
    }
  }
}
