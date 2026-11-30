import { useRef, useState, type FormEvent } from 'react'
import { Check, Plus, Trash2 } from 'lucide-react'
import { errorText, type OwnerApi, type Profile } from './api'
import { Loading, Problem, useResource } from './ui'

export function BusinessProfile({ api, version, refresh }: { api: OwnerApi; version: number; refresh: () => void }) {
  const profile = useResource(api.profile, version)
  return <section className="panel">
    <div className="section-heading"><div><h2>Business profile</h2><p>Choose the business name and information the receptionist can share with callers.</p></div></div>
    <Problem message={profile.error} retry={refresh} />
    {!profile.data && !profile.error && <Loading text="Loading business profile…" />}
    {profile.data && <ProfileForm profile={profile.data} api={api} saved={value => { profile.setData(value); refresh() }} />}
  </section>
}

function ProfileForm({ profile, api, saved }: { profile: Profile; api: OwnerApi; saved: (profile: Profile) => void }) {
  const [name, setName] = useState(profile.display_name)
  const [business, setBusiness] = useState(profile.business_name)
  const [facts, setFacts] = useState(() => Object.entries(profile.approved_business_facts).map(([topic, value], id) => ({ id, topic, value })))
  const nextFact = useRef(facts.length)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  function changeFact(id: number, field: 'topic' | 'value', text: string) {
    setFacts(items => items.map(item => item.id === id ? { ...item, [field]: text } : item))
    setNotice('')
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    setNotice('')
    setError('')
    const entries = facts.map(({ topic, value }) => [topic.trim(), value.trim()] as const)
    if (!name.trim() || !business.trim() || entries.some(([topic, value]) => !topic || !value)) {
      setError('Enter both names and complete each fact, or remove empty rows.')
      return
    }
    if (new Set(entries.map(([topic]) => topic.toLowerCase())).size !== entries.length) {
      setError('Use a different topic for each approved fact.')
      return
    }
    setBusy(true)
    try {
      saved(await api.saveProfile({ display_name: name.trim(), business_name: business.trim(), approved_business_facts: Object.fromEntries(entries) }))
      setNotice('Business profile saved. New calls can use these facts.')
    } catch (error) { setError(errorText(error)) }
    finally { setBusy(false) }
  }

  return <form className="stack" onSubmit={save}>
    <div className="profile-fields">
      <label>Owner name<input value={name} onChange={event => { setName(event.target.value); setNotice('') }} maxLength={160} disabled={busy} required /></label>
      <label>Business name<input value={business} onChange={event => { setBusiness(event.target.value); setNotice('') }} maxLength={160} disabled={busy} required /></label>
    </div>
    <div className="stack compact">
      <div><h3>Approved public facts</h3><p className="muted">Write each answer the way you want it read aloud. For example, “We’re open Monday to Saturday from 9 AM to 7 PM.”</p></div>
      {facts.map(({ id, topic, value }, index) => <div className="profile-fact" key={id}>
        <label>Topic<input aria-label={'Fact ' + (index + 1) + ' topic'} value={topic} onChange={event => changeFact(id, 'topic', event.target.value)} placeholder="Opening hours" maxLength={160} disabled={busy} required /></label>
        <label>Approved answer<textarea aria-label={'Fact ' + (index + 1) + ' approved answer'} value={value} onChange={event => changeFact(id, 'value', event.target.value)} rows={2} maxLength={1600} disabled={busy} required /></label>
        <button className="icon-button" type="button" aria-label={'Remove fact ' + (index + 1)} disabled={busy} onClick={() => { setFacts(items => items.filter(item => item.id !== id)); setNotice('') }}><Trash2 size={17} /></button>
      </div>)}
    </div>
    <Problem message={error} />
    {notice && <p role="status" className="success"><Check size={17} />{notice}</p>}
    <div className="actions">
      <button type="button" className="secondary" disabled={busy || facts.length >= 30} onClick={() => {
        const id = nextFact.current++
        setFacts(items => [...items, { id, topic: '', value: '' }])
        setNotice('')
      }}><Plus size={17} /> Add public fact</button>
      <button className="primary" disabled={busy}>{busy ? 'Saving…' : 'Save business profile'}</button>
    </div>
  </form>
}
