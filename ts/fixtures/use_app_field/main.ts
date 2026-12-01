import { App, mountApp, mumuElement } from 'mumulib'
import Field from './field.sfc.html'

customElements.define('my-field', mumuElement(Field))

class Titled extends App<{ title: string }> {
  static state = { title: 'Things to do' }

  get label(): string {
    return 'Title'
  }
}

mountApp(Titled)
