import { events } from 'mumulib'

const heard = document.querySelector<HTMLPreElement>('#heard')!
const say = (line: string) => (heard.textContent += `${line}\n`)

const news = events.source('/news.sse')
news.onopen = () => say(`news open ${news.readyState}`)
news.onmessage = (event) => say(`news ${event.data}`)

const weather = events.source('weather.sse')
weather.addEventListener('forecast', (event: MessageEvent<string>) =>
  say(`weather forecast ${event.data}`),
)

const missing = events.source('/missing.sse')
missing.onerror = () => say(`missing error ${missing.readyState}`)

Object.assign(window, {
  closeWeather: () => weather.close(),
  states: () => [news, weather, missing].map((source) => source.readyState),
  another: () => events.source('/another.sse'),
})
document.body.dataset.listening = 'true'
