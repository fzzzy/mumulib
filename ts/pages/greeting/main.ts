import { App, mountApp, mumuElement, sync } from 'mumulib'
import GreetingEditor from './greeting-editor.sfc.html'

customElements.define('greeting-editor', mumuElement(GreetingEditor))

class Greeting extends App<{ greeting: { text: string } }> {
  static state = { greeting: { text: '' } }

  get text(): string {
    return this.state.greeting.text
  }

  async change(event: CustomEvent<{ text: string }>): Promise<void> {
    await fetch('/greeting/text.json', {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(event.detail.text),
    })
  }
}

mountApp(Greeting)
await sync.bind('greeting', '/greeting')
