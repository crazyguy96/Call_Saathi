import { useState, type FormEvent, type ReactNode } from 'react'
import { Bug, Check, ChevronDown, Download, Mic, Pencil, Plus, Settings2, Square } from 'lucide-react'
import { errorText, formatDate, routes, type CallHandling, type Contact, type Group, type OwnerApi, type Route, type RulePreview, type Rules, type Settings as SettingsValue } from './api'
import { Dialog, Empty, Loading, Problem, useRecorder, useResource } from './ui'
import { BusinessProfile } from './BusinessProfile'

export const sampleRule = "I'm busy until tomorrow 6 PM. Handle customer calls, but let family calls through."
const groups: Record<Group, string> = { family: 'Family', customer: 'Customer', other: 'Other' }
const handling: Record<CallHandling, string> = { rules: 'Follow routing rules', ring_owner: 'I’ll take the call', ai_handle: 'AI answers' }

function RuleDetails({ rules, contacts, timezone }: { rules: Rules; contacts?: Contact[]; timezone: string }) {
  const activeUntil = rules.busy_until && Date.parse(rules.busy_until) > Date.now() ? rules.busy_until : null
  return <dl className="facts">
    <div><dt>Default route</dt><dd>{routes[rules.default_route]}</dd></div>
    <div><dt>Busy mode</dt><dd>{activeUntil ? 'Until ' + formatDate(activeUntil, timezone) : 'Off'}</dd></div>
    {activeUntil && <div><dt>While busy</dt><dd>{routes[rules.busy_route]}</dd></div>}
    {Object.entries(rules.group_routes).map(([group, route]) => <div key={group}><dt>{groups[group as Group]}</dt><dd>{routes[route]}</dd></div>)}
    {rules.contact_overrides.map(item => <div key={item.contact_id}><dt>{contacts?.find(contact => contact.contact_id === item.contact_id)?.name ?? 'Contact override'}</dt><dd>{routes[item.route]}</dd></div>)}
  </dl>
}

export function SettingsPage({ api, version, refresh, timezone, initialRule }: {
  api: OwnerApi; version: number; refresh: () => void; timezone: string; initialRule: string
}) {
  const rules = useResource(api.rules, version, 12000)
  const contacts = useResource(api.contacts, version, 12000)
  const preferences = useResource(api.settings, version)
  const [text, setText] = useState(initialRule)
  const [preview, setPreview] = useState<RulePreview>()
  const [ruleBusy, setRuleBusy] = useState('')
  const [ruleError, setRuleError] = useState('')
  const [ruleNote, setRuleNote] = useState('')
  const [editing, setEditing] = useState<Contact | 'new' | null>(null)
  const [reporting, setReporting] = useState(false)
  const [savingFallback, setSavingFallback] = useState(false)
  const [fallbackError, setFallbackError] = useState('')
  const [busyModeError, setBusyModeError] = useState('')
  const recorder = useRecorder()
  const [dictating, setDictating] = useState(false)
  const [dictationError, setDictationError] = useState('')
  const ruleInputBusy = recorder.recording || recorder.starting || dictating

  async function prepare(event: FormEvent) {
    event.preventDefault()
    if (!text.trim() || ruleBusy || ruleInputBusy) return
    setRuleBusy('Preparing preview…'); setRuleError(''); setRuleNote('')
    try { setPreview(await api.parseRules(text.trim())) }
    catch (error) { setRuleError(errorText(error)) }
    finally { setRuleBusy('') }
  }
  async function confirm() {
    if (!preview || ruleBusy) return
    setRuleBusy('Saving rules…'); setRuleError('')
    try { await api.saveRules(preview.rules); setPreview(undefined); setRuleNote('Routing rules saved.'); refresh() }
    catch (error) { setRuleError(errorText(error)) }
    finally { setRuleBusy('') }
  }
  function cancel() { setPreview(undefined); setRuleError('') }

  async function toggleFallback(enabled: boolean) {
    setSavingFallback(true); setFallbackError('')
    try { preferences.setData(await api.setUnknownFallback(enabled)); refresh() }
    catch (error) { setFallbackError(errorText(error)) }
    finally { setSavingFallback(false) }
  }

  async function saveRouting(patch: Partial<Pick<Rules, 'busy_until' | 'default_route' | 'busy_route'>>) {
    if (!rules.data || ruleBusy) return
    setRuleBusy('Saving call routing…'); setBusyModeError('')
    try {
      rules.setData(await api.saveRules({ ...rules.data, ...patch }))
      setPreview(undefined)
      refresh()
    } catch (error) { setBusyModeError(errorText(error)) }
    finally { setRuleBusy('') }
  }

  const busyUntil = rules.data?.busy_until
  const busyMode = Boolean(busyUntil && Date.parse(busyUntil) > Date.now())

  async function transcribeRule(blob: Blob) {
    setDictating(true); setDictationError('')
    try { setText((await api.transcribe(blob)).text) }
    catch (error) { setDictationError(errorText(error)) }
    finally { setDictating(false) }
  }

  return <div className="stack">
    <section className="panel"><h2>Call controls</h2>
      <Problem message={preferences.error || fallbackError} retry={preferences.error ? refresh : undefined} />
      {!preferences.data && !preferences.error && <Loading />}
      {preferences.data && <SettingSwitch label="Let AI answer unknown callers" checked={preferences.data.unknown_ai_fallback} disabled={savingFallback} onChange={enabled => void toggleFallback(enabled)}>
        {preferences.data.unknown_ai_fallback ? 'When an unknown caller is routed to ring you, AI answers after ' + preferences.data.unknown_ring_seconds + ' seconds.' : 'Unknown callers routed to ring you stay with you.'}
      </SettingSwitch>}
      {rules.data && <SettingSwitch label="Busy mode" checked={busyMode} disabled={Boolean(ruleBusy)} onChange={enabled =>
        void saveRouting({ busy_until: enabled ? new Date(Date.now() + 60 * 60_000).toISOString() : null })}>
        {busyMode && busyUntil ? 'On until ' + formatDate(busyUntil, timezone) + '.' : 'Turn on for one hour using your current busy route.'}
      </SettingSwitch>}
      {rules.data && <div className="stack compact">
        <label>Default call route<select value={rules.data.default_route} disabled={Boolean(ruleBusy)}
          onChange={event => void saveRouting({ default_route: event.target.value as Route })}>
          {Object.entries(routes).map(([route, label]) => <option key={route} value={route}>{label}</option>)}
        </select></label>
        <label>While busy<select value={rules.data.busy_route} disabled={Boolean(ruleBusy)}
          onChange={event => void saveRouting({ busy_route: event.target.value as Route })}>
          {Object.entries(routes).map(([route, label]) => <option key={route} value={route}>{label}</option>)}
        </select></label>
      </div>}
      <Problem message={busyModeError} />
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>Contacts</h2><p>Switch AI answering and call history on or off for each contact.</p></div><button className="secondary" onClick={() => setEditing('new')}><Plus size={17} /> Add contact</button></div>
      <Problem message={contacts.error} retry={refresh} />
      {!contacts.data && !contacts.error && <Loading />}
      {contacts.data?.length === 0 && <Empty title="No contacts yet">Add a caller to set group-based routing.</Empty>}
      {contacts.data?.map(contact => <ContactControls key={contact.contact_id} api={api} contact={contact} edit={() => setEditing(contact)} saved={value => {
        contacts.setData(list => list?.map(item => item.contact_id === value.contact_id ? value : item))
        refresh()
      }} />)}
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>Smart routing</h2><p>Tell CallSaathi what to do when someone calls.</p></div><Settings2 size={22} className="muted" /></div>
      <form className="stack compact" onSubmit={prepare}>
        <label>Routing instruction<textarea rows={3} value={text} placeholder={sampleRule} onChange={event => setText(event.target.value)} /></label>
        <div className="actions">
          <button className="primary" disabled={!text.trim() || Boolean(ruleBusy) || ruleInputBusy}>{ruleBusy || 'Preview rule'}</button>
          {preferences.data?.mode === 'live' && <button type="button" className="secondary" disabled={Boolean(ruleBusy) || recorder.starting || dictating} onClick={() => recorder.recording ? recorder.stop() : void recorder.start(blob => void transcribeRule(blob))}>
            {recorder.recording ? <Square size={17} /> : <Mic size={17} />}{recorder.recording ? 'Finish dictating' : recorder.starting ? 'Opening microphone…' : dictating ? 'Transcribing rule…' : 'Dictate rule'}
          </button>}
          <button type="button" className="secondary" disabled={Boolean(ruleBusy) || ruleInputBusy} onClick={() => setText(sampleRule)}>Use example rule</button>
        </div>
      </form>
      <Problem message={dictationError || recorder.error} />
      <Problem message={preview ? '' : ruleError} />
      {ruleNote && <p role="status" className="success"><Check size={18} />{ruleNote}</p>}
    </section>
    <section className="panel"><h2>Current routing</h2>
      <Problem message={rules.error} retry={refresh} />
      {!rules.data && !rules.error && <Loading />}
      {rules.data && <RuleDetails rules={rules.data} contacts={contacts.data} timezone={timezone} />}
    </section>
    {preferences.data && <section className="panel"><h2>Call retention</h2><p>After {preferences.data.retention_days} days, CallSaathi removes the call, recording, transcript, recap, and linked tasks and reminders. Turn on <strong>Keep call history</strong> for a contact to keep their records.</p></section>}
    <BusinessProfile api={api} version={version} refresh={refresh} />
    <section className="panel"><h2>Language</h2><Problem message={preferences.error} retry={refresh} />
      {!preferences.data && !preferences.error && <Loading />}
      {preferences.data && <LanguageForm key={preferences.data.preferred_language} api={api} settings={preferences.data} refresh={refresh} />}
    </section>
    <section className="panel"><div className="section-heading"><div><h2>Support</h2><p>Describe a problem and download a report to share.</p></div><button className="secondary" onClick={() => setReporting(true)}><Bug size={17} /> Report a bug</button></div></section>
    {preview && <Dialog title="Review routing changes" close={cancel} locked={Boolean(ruleBusy)}><div className="dialog-body stack">
      <p>{preview.explanation}</p><RuleDetails rules={preview.rules} contacts={contacts.data} timezone={timezone} />
      <Problem message={ruleError} />
      <div className="actions"><button className="secondary" onClick={cancel} disabled={Boolean(ruleBusy)}>Cancel</button><button className="primary" disabled={Boolean(ruleBusy)} onClick={() => void confirm()}><Check size={17} />{ruleBusy || 'Confirm rules'}</button></div>
    </div></Dialog>}
    {editing && <ContactForm api={api} contact={editing === 'new' ? undefined : editing} close={() => setEditing(null)} saved={() => { setEditing(null); refresh() }} />}
    {reporting && <BugReport close={() => setReporting(false)} />}
  </div>
}

function SettingSwitch({ label, accessibleLabel = label, checked, disabled, onChange, children }: {
  label: string; accessibleLabel?: string; checked: boolean; disabled?: boolean
  onChange: (checked: boolean) => void; children?: ReactNode
}) {
  return <div className="setting-switch-row">
    <div><strong>{label}</strong>{children && <small>{children}</small>}</div>
    <button type="button" className="setting-switch" role="switch" aria-label={accessibleLabel} aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}>
      <span className="switch-track" aria-hidden="true" /><span aria-hidden="true">{checked ? 'On' : 'Off'}</span>
    </button>
  </div>
}

function ContactControls({ api, contact, edit, saved }: { api: OwnerApi; contact: Contact; edit: () => void; saved: (contact: Contact) => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const aiAnswers = contact.effective_route === 'ai_handle' || contact.effective_route === 'take_message'
  const routeMessage = (contact.call_handling ?? 'rules') === 'rules'
    ? 'From your routing rules: ' + routes[contact.effective_route] + '.'
    : aiAnswers ? 'AI takes this contact’s calls.' : 'This contact rings you directly.'

  async function change(fields: Pick<Contact, 'keep_history' | 'call_handling'>) {
    setBusy(true); setError('')
    const { contact_id, number, name, group } = contact
    try { saved(await api.saveContact({ contact_id, number, name, group, ...fields })) }
    catch (error) { setError(errorText(error)) }
    finally { setBusy(false) }
  }

  return <article className="contact-controls">
    <div className="contact-row"><div><strong>{contact.name}</strong><small>{contact.number} · {groups[contact.group]}</small></div>
      <button className="icon-button" aria-label={'Edit ' + contact.name} onClick={edit} disabled={busy}><Pencil size={17} /></button></div>
    <SettingSwitch label="AI answers" accessibleLabel={'AI answers for ' + contact.name} checked={aiAnswers} disabled={busy} onChange={enabled => void change({ call_handling: enabled ? 'ai_handle' : 'ring_owner' })}>{routeMessage}</SettingSwitch>
    <SettingSwitch label="Keep call history" accessibleLabel={'Keep call history for ' + contact.name} checked={Boolean(contact.keep_history)} disabled={busy} onChange={enabled => void change({ keep_history: enabled })}>
      {contact.keep_history ? 'Keep this contact’s recordings and call details.' : 'Use the automatic deletion period.'}
    </SettingSwitch>
    {busy && <p className="muted" role="status">Saving contact settings…</p>}
    <Problem message={error} />
  </article>
}

function LanguageForm({ api, settings, refresh }: { api: OwnerApi; settings: SettingsValue; refresh: () => void }) {
  const [value, setValue] = useState(settings.preferred_language)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function save(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('')
    try { await api.setLanguage(value); refresh() }
    catch (error) { setError(errorText(error)) }
    finally { setBusy(false) }
  }
  return <form className="stack compact" onSubmit={save}>
    <label>Preferred language<span className="select-wrap"><select value={value} onChange={event => setValue(event.target.value)}>
      {!['en-IN', 'hi-IN', 'mixed'].includes(settings.preferred_language) && <option>{settings.preferred_language}</option>}
      <option value="en-IN">English (India)</option><option value="hi-IN">Hindi</option><option value="mixed">Mixed</option>
    </select><ChevronDown size={17} /></span></label>
    <button className="secondary" disabled={busy || value === settings.preferred_language}>{busy ? 'Saving…' : 'Save language'}</button>
    <Problem message={error} />
  </form>
}

function ContactForm({ api, contact, close, saved }: { api: OwnerApi; contact?: Contact; close: () => void; saved: () => void }) {
  const [name, setName] = useState(contact?.name ?? '')
  const [number, setNumber] = useState(contact?.number ?? '')
  const [group, setGroup] = useState<Group>(contact?.group ?? 'other')
  const [callHandling, setCallHandling] = useState<CallHandling>(contact?.call_handling ?? 'rules')
  const [keepHistory, setKeepHistory] = useState(contact?.keep_history ?? false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function save(event: FormEvent) {
    event.preventDefault()
    if (!name.trim() || !number.trim() || busy) return
    setBusy(true); setError('')
    try { await api.saveContact({ contact_id: contact?.contact_id, name: name.trim(), number: number.trim(), group, call_handling: callHandling, keep_history: keepHistory }); saved() }
    catch (error) { setError(errorText(error)) }
    finally { setBusy(false) }
  }
  return <Dialog title={contact ? 'Edit contact' : 'Add contact'} close={close} locked={busy}><form className="dialog-body stack" onSubmit={save}>
    <label>Name<input value={name} onChange={event => setName(event.target.value)} required /></label>
    <label>Phone number<input type="tel" value={number} onChange={event => setNumber(event.target.value)} required /></label>
    <label>Group<span className="select-wrap"><select value={group} onChange={event => setGroup(event.target.value as Group)}>{Object.entries(groups).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select><ChevronDown size={17} /></span></label>
    <label>Who answers<span className="select-wrap"><select value={callHandling} onChange={event => setCallHandling(event.target.value as CallHandling)}>{Object.entries(handling).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select><ChevronDown size={17} /></span></label>
    <label className="inline-check"><input type="checkbox" checked={keepHistory} onChange={event => setKeepHistory(event.target.checked)} /> Keep call history for this contact</label>
    <p className="muted">Includes the recordings, transcripts, recaps, and related tasks. Leave off to use automatic deletion.</p>
    <Problem message={error} />
    <div className="actions"><button type="button" className="secondary" onClick={close} disabled={busy}>Cancel</button><button className="primary" disabled={busy || !name.trim() || !number.trim()}>{busy ? 'Saving…' : 'Save contact'}</button></div>
  </form></Dialog>
}

function BugReport({ close }: { close: () => void }) {
  const [summary, setSummary] = useState('')
  const [details, setDetails] = useState('')
  const [downloaded, setDownloaded] = useState(false)

  function download(event: FormEvent) {
    event.preventDefault()
    if (!summary.trim() || !details.trim()) return
    const date = new Date().toISOString()
    const report = ['CallSaathi bug report', date, '', summary.trim(), '', details.trim()].join('\n')
    const url = URL.createObjectURL(new Blob([report], { type: 'text/plain;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'callsaathi-bug-report-' + date.slice(0, 10) + '.txt'
    document.body.append(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    setDownloaded(true)
  }

  return <Dialog title="Report a bug" close={close}><form className="dialog-body stack" onSubmit={download}>
    <label>Summary<input value={summary} maxLength={120} onChange={event => setSummary(event.target.value)} required /></label>
    <label>What happened?<textarea rows={4} value={details} maxLength={4000} placeholder="Describe what you did and what you expected." onChange={event => setDetails(event.target.value)} required /></label>
    <div className="actions"><button type="button" className="secondary" onClick={close}>Close</button><button className="primary" disabled={!summary.trim() || !details.trim()}><Download size={17} /> Download report</button></div>
    {downloaded && <p role="status" className="muted">Report downloaded. You can share it with support.</p>}
  </form></Dialog>
}
