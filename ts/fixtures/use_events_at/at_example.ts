import { events } from 'mumulib'

events.at(new URLSearchParams(location.search).get('at') ?? '/')

const heard = document.querySelector<HTMLPreElement>('#heard')!
const say = (line: string) => (heard.textContent += `${line}\n`)

const own = events.source('/fixtures/use_events_at/own.sse')
own.onmessage = (event) => say(`own ${event.data}`)
const outside = events.source('/outside.sse')
outside.onmessage = (event) => say(`outside ${event.data}`)
const remote = events.source('https://feeds.example/remote.sse')
remote.onmessage = (event) => say(`remote ${event.data}`)

Object.assign(window, {
  closeAll: () => {
    for (const source of [own, outside, remote, own]) source.close()
  },
})
document.body.dataset.listening = 'true'
