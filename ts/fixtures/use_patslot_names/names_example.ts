import { patslot } from 'mumulib'

window.onload = async () => {
  await patslot.fill_body({
    people: [
      patslot.clone_pat('person.row', { name: 'Ada' }),
      patslot.clone_pat('person.row', { name: 'Grace' }),
    ],
    name: 'Town',
    'item.name': 'dotted',
    '2 col': 'spaced',
    'a=b': 'divided once',
    plain: 'plain',
  })
  document.body.dataset.filled = 'yes'
}
