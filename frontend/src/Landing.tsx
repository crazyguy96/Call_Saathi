import { useRef, useState } from 'react'
import {
  ArrowDown, ArrowRight, AudioLines, Bell, CalendarClock, Check, ChevronDown, Clock3,
  FileText, GitBranch, History, LockKeyhole, Mic, Phone, PhoneIncoming, Play, ShieldCheck, Square,
} from 'lucide-react'
import mark from './assets/callsaathi-mark.png'
import standardAudio from './assets/landing-standard.mp3'
import busyAudio from './assets/landing-busy.mp3'
import './landing.css'

const regularGreeting = 'Thanks. Who’s calling, and what would you like me to pass along?'
const busyGreeting = 'The owner is unavailable right now. I can take a short message. Who’s calling?'
const sampleMessage = 'Could you call me tomorrow at 11 about the delivery?'
const waveform = Array.from({ length: 56 }, (_, index) =>
  Math.round(7 + Math.abs(Math.sin(index * 1.79) * Math.sin(index * .36)) * 33))

const callStages = [
  { label: 'Ringing', heading: 'Priya Mehta', caption: 'Incoming call', button: 'Let AI answer', icon: PhoneIncoming },
  { label: 'AI answers', heading: 'CallSaathi', caption: 'Asks for permission to record', button: 'Hear the greeting', icon: AudioLines },
  { label: 'Follow-up saved', heading: 'Call Priya back', caption: 'Tomorrow at 11:00 AM', button: 'See the call recap', icon: CalendarClock },
] as const

const routes = [
  { label: 'AI answers', title: 'Let the AI handle the conversation.', detail: 'The receptionist asks permission, collects what matters, and can answer from information you’ve approved in your business profile.', result: 'The caller talks to the AI receptionist.', icon: AudioLines },
  { label: 'Take a message', title: 'Give callers a place to leave a message.', detail: 'The receptionist says you’re unavailable, collects the caller’s name and message, and closes after it has what it needs.', result: 'The AI takes a message and saves the follow-up.', icon: FileText },
  { label: 'Ring the owner', title: 'Keep selected calls with you.', detail: 'Choose this route for callers you want to answer yourself. For unknown callers routed to you, an optional handoff gives the AI the call if you leave it ringing.', result: 'The call rings for you first.', icon: Phone },
  { label: 'Block', title: 'Decline calls you don’t want to field.', detail: 'Use a block rule for a caller or group. The simulator ends the call without opening an AI conversation.', result: 'The call is blocked.', icon: ShieldCheck },
] as const

const questions = [
  { question: 'Can I try it without connecting my phone?', answer: 'Yes. Open the workspace and start Simulate a call. Speak as the caller to hear the receptionist, then open Call History to see what was saved.' },
  { question: 'When does a simulated call get recorded?', answer: 'The receptionist asks for permission first. After consent, CallSaathi saves both the caller’s voice and the AI’s replies. If consent is declined or withdrawn, the app discards the call.' },
  { question: 'Can I delete the audio and keep the recap?', answer: 'Yes. Open the call in Call History and delete its recording. The transcript, recap, and related tasks stay in the call record.' },
  { question: 'What happens when I turn on Busy mode?', answer: 'The toggle applies your While busy route for one hour. Contact and group rules take priority. The sample switch on this page only changes the greeting you hear here.' },
  { question: 'What can I ask Jarvis?', answer: 'Ask about callers, messages, pending tasks, and reminders in your workspace. Start voice once and Jarvis listens again after each spoken reply.' },
  { question: 'Can CallSaathi answer my real phone right now?', answer: 'This preview uses simulated calls. Real phone calls require a separate telephony setup.' },
] as const

function RingingPhone() {
  const [stage, setStage] = useState(0)
  const active = callStages[stage]
  const Icon = active.icon

  return <div className="phone-scene" aria-label="Interactive example call">
    <div className="phone-grid" aria-hidden="true" />
    <div className="phone-orbits" data-stage={stage} aria-hidden="true"><i /><i /><i /></div>
    <div className="device" data-stage={stage}>
      <div className="device-screen">
        <div className="device-top"><span>9:41</span><i /><span aria-hidden="true">▮▮▮</span></div>
        <div className="device-content" key={stage} aria-live="polite">
          <span className="device-avatar"><Icon size={32} strokeWidth={1.6} /></span>
          <p>{active.caption}</p><strong>{active.heading}</strong>
          {stage === 0 && <small>Calling your business</small>}
          {stage === 1 && <small>Recording begins after consent</small>}
          {stage === 2 && <small>Delivery enquiry</small>}
        </div>
        {stage === 0
          ? <button className="device-action" onClick={() => setStage(1)}><Phone size={16} /> {active.button}</button>
          : <a className="device-action" href={stage === 1 ? '#recording' : '#recap'}>{active.button}<ArrowRight size={14} /></a>}
        <div className="device-home" aria-hidden="true" />
      </div>
    </div>
    <div className="phone-route"><GitBranch size={16} /><div><small>CALL ROUTE</small><strong>{stage === 0 ? 'Incoming' : 'AI receptionist'}</strong></div></div>
    <div className="phone-status"><span /><div><small>EXAMPLE CALL</small><strong>{active.label}</strong></div></div>
    <div className="phone-controls" aria-label="Preview call stages">
      {callStages.map(({ label }, index) => <button type="button" key={label} aria-pressed={stage === index} onClick={() => setStage(index)}>{label}</button>)}
    </div>
  </div>
}

function VoiceSample() {
  const [busy, setBusy] = useState(false)
  const [playing, setPlaying] = useState(false)
  const [failed, setFailed] = useState(false)
  const audio = useRef<HTMLAudioElement>(null)
  const attempt = useRef(0)

  function stop() {
    attempt.current++
    if (audio.current) {
      audio.current.pause()
      audio.current.currentTime = 0
    }
    setPlaying(false)
  }

  async function play() {
    const clip = audio.current
    if (!clip) return
    if (!clip.paused) { stop(); return }
    const request = ++attempt.current
    setFailed(false)
    try {
      await clip.play()
      if (attempt.current === request) setPlaying(true)
    } catch {
      if (attempt.current === request) setFailed(true)
    }
  }

  return <div className="voice-console" id="recording">
    <div className="console-title"><span><AudioLines size={20} /></span><div><h3>Receptionist voice sample</h3><p>Heart · English</p></div></div>
    <div className="sample-player">
      <button className="sample-play" type="button" onClick={() => void play()} aria-label={playing ? 'Stop voice sample' : 'Play voice sample'}>{playing ? <Square size={19} /> : <Play size={19} />}</button>
      <div className={'sample-wave' + (playing ? ' is-playing' : '')} aria-hidden="true">
        {waveform.map((height, index) => <i key={index} style={{ height, animationDelay: `${index * -34}ms` }} />)}
      </div>
    </div>
    <audio ref={audio} src={busy ? busyAudio : standardAudio} preload="none" onEnded={stop} />
    {failed && <p role="status">The sample couldn’t play. Press play to retry.</p>}
    <blockquote>“{busy ? busyGreeting : regularGreeting}”</blockquote>
    <button type="button" className="busy-switch" role="switch" aria-checked={busy} onClick={() => {
      stop()
      setFailed(false)
      setBusy(value => !value)
    }}><span /> Busy mode</button>
  </div>
}

function RoutingOptions() {
  const [selected, setSelected] = useState(0)
  const route = routes[selected]
  const Icon = route.icon
  return <div className="routing-options">
    <div className="route-buttons" aria-label="Example call routes">
      {routes.map(({ label, icon: OptionIcon }, index) =>
        <button key={label} type="button" aria-pressed={selected === index} onClick={() => setSelected(index)}>
          <OptionIcon size={19} /> {label}<ArrowRight size={16} />
        </button>)}
    </div>
    <div className="route-example" aria-live="polite">
      <span className="route-icon"><Icon size={28} /></span>
      <h3>{route.title}</h3><p>{route.detail}</p>
      <div><Check size={17} /> {route.result}</div>
    </div>
  </div>
}

export function Landing({ start }: { start: (simulate: boolean) => void }) {
  return <div className="call-landing" id="top">
    <header className="landing-nav landing-frame">
      <a className="landing-brand" href="#top"><img src={mark} width="39" height="39" alt="" />CallSaathi</a>
      <nav aria-label="Public navigation">
        <a href="#how-it-works">How it works</a><a href="#routing">Routing</a><a href="#jarvis">Jarvis</a><a href="#about">About</a><a href="#questions">FAQ</a>
      </nav>
      <button className="landing-outline" onClick={() => start(false)}>Sign in <ArrowRight size={16} /></button>
    </header>
    <main>
      <section className="landing-hero landing-frame" aria-labelledby="landing-title">
        <div className="hero-copy">
          <p className="landing-kicker"><i /> AI RECEPTIONIST</p>
          <h1 id="landing-title">Miss a call.<br /><em>Keep the<br />conversation.</em></h1>
          <p className="hero-lede">CallSaathi answers when you’re away, remembers what the caller needed, and shows you what to do next.</p>
          <div className="landing-actions">
            <button className="landing-primary" onClick={() => start(true)}>Try a simulated call <ArrowRight size={18} /></button>
            <a className="landing-text-link" href="#recording"><Play size={15} /> Hear the AI</a>
          </div>
        </div>
        <RingingPhone />
        <a className="hero-scroll" href="#how-it-works"><ArrowDown size={17} /> See what happens to a call</a>
      </section>

      <section className="landing-section landing-frame" id="how-it-works" aria-labelledby="flow-heading">
        <div className="section-heading-landing">
          <p className="landing-kicker"><i /> HOW IT WORKS</p>
          <h2 id="flow-heading">From first ring<br />to <em>next step.</em></h2>
          <p>A caller asks about a delivery. Follow that one request from the phone to the callback in your workspace.</p>
        </div>
        <div className="workflow">
          <article><span className="feature-icon"><PhoneIncoming size={23} /></span><h3>The call comes in</h3><p>Your saved routing rules tell CallSaathi whether to answer, take a message, ring you, or block the call.</p></article>
          <article><span className="feature-icon"><ShieldCheck size={23} /></span><h3>The AI asks permission</h3><p>The receptionist introduces itself, asks to record, and collects the caller’s name and reason for calling.</p></article>
          <article><span className="feature-icon"><History size={23} /></span><h3>You catch up</h3><p>Open Call History for the recording and transcript, Messages for recaps, and Notifications for tasks and reminders.</p></article>
        </div>
      </section>

      <section className="landing-band" aria-labelledby="voice-heading">
        <div className="landing-frame landing-split">
          <div className="section-heading-landing">
            <p className="landing-kicker"><i /> RECEPTIONIST VOICE</p>
            <h2 id="voice-heading">Hear how it <em>answers.</em></h2>
            <p>Play the normal post-consent greeting, then switch on Busy mode in this sample to compare how the receptionist offers to take a message.</p>
            <p className="landing-note"><LockKeyhole size={17} /> Sample playback uses a fictional call.</p>
          </div>
          <VoiceSample />
        </div>
      </section>

      <section className="landing-section landing-frame recap-section" id="recap" aria-labelledby="records-heading">
        <div className="section-heading-landing">
          <p className="landing-kicker"><i /> THE WORKSPACE</p>
          <h2 id="records-heading">Pick up where<br />the <em>call left off.</em></h2>
          <p>Recording, recap, and follow-up are linked to the same call, so you can see where each detail came from.</p>
        </div>
        <div className="workspace-preview">
          <div className="workspace-preview-top"><span><PhoneIncoming size={19} /> Priya Mehta</span><small>EXAMPLE CALL</small></div>
          <div className="workspace-preview-grid">
            <article><AudioLines size={21} /><h3>Recording and transcript</h3><p>Play both sides of the conversation or scan what was said.</p><blockquote>“{sampleMessage}”</blockquote></article>
            <article><FileText size={21} /><h3>Call recap</h3><p>See why the person called and what they asked you to do.</p><div className="preview-example">Priya wants to discuss her delivery and asked for a callback.</div></article>
            <article><CalendarClock size={21} /><h3>Task and reminder</h3><p>See the callback request and its due time in Notifications.</p><div className="preview-example"><strong>Call Priya back</strong><small>Tomorrow · 11:00 AM</small></div></article>
          </div>
        </div>
      </section>

      <section className="landing-band" id="routing" aria-labelledby="routing-heading">
        <div className="landing-frame landing-split">
          <div className="section-heading-landing">
            <p className="landing-kicker"><i /> CALL ROUTING</p>
            <h2 id="routing-heading">Decide who<br /><em>picks up.</em></h2>
            <p>Set a default route, choose what happens while you’re busy, and give specific contacts or groups their own rules.</p>
            <p className="landing-note"><Clock3 size={17} /> The Busy mode shortcut applies your chosen route for one hour.</p>
          </div>
          <RoutingOptions />
        </div>
      </section>

      <section className="landing-section landing-frame landing-split" id="jarvis" aria-labelledby="jarvis-heading">
        <div className="section-heading-landing">
          <p className="landing-kicker"><i /> JARVIS</p>
          <h2 id="jarvis-heading">Ask your calls<br /><em>out loud.</em></h2>
          <p>Start voice and ask about the calls and tasks in your workspace. Jarvis answers aloud and listens again when it finishes speaking.</p>
        </div>
        <div className="jarvis-example">
          <span className="jarvis-mic"><Mic size={29} /></span>
          <h3>Try asking Jarvis</h3>
          <ul><li>“Who called me today?”</li><li>“What does Priya need?”</li><li>“Which callbacks are due tomorrow?”</li></ul>
        </div>
      </section>

      <section className="landing-section landing-frame consent-section" aria-labelledby="consent-heading">
        <div className="section-heading-landing">
          <p className="landing-kicker"><i /> RECORDING CONTROLS</p>
          <h2 id="consent-heading">The caller chooses.<br /><em>You manage the record.</em></h2>
        </div>
        <div className="workflow consent-grid">
          <article><span className="feature-icon"><LockKeyhole size={23} /></span><h3>Consent comes first</h3><p>The simulated conversation is saved only after the caller agrees. Declining or withdrawing consent discards the call.</p></article>
          <article><span className="feature-icon"><AudioLines size={23} /></span><h3>Play or delete audio</h3><p>Load audio from the call record. You can remove just the recording and keep the transcript and recap.</p></article>
          <article><span className="feature-icon"><Bell size={23} /></span><h3>Choose what to keep</h3><p>Call records follow the workspace retention period. Enable Keep call history for contacts whose calls you want to retain.</p></article>
        </div>
      </section>

      <section className="landing-section landing-frame landing-split landing-about" id="about" aria-labelledby="about-heading">
        <div className="section-heading-landing">
          <p className="landing-kicker"><i /> ABOUT CALLSAATHI</p>
          <h2 id="about-heading">Built for the calls<br /><em>you can’t take.</em></h2>
          <p>CallSaathi brings the receptionist and the follow-up into one workspace. The person calling can leave the details in their own words, and you can pick up the conversation when you’re free.</p>
        </div>
        <dl className="about-scenarios">
          <div><dt>Business owners</dt><dd>Catch customer requests, delivery questions, and callback times while you’re helping someone else.</dd></div>
          <div><dt>Independent professionals</dt><dd>Stay focused during appointments, then review client messages and the next actions together.</dd></div>
          <div><dt>Personal calls</dt><dd>Give family and other priority contacts a different route from unknown callers.</dd></div>
        </dl>
      </section>

      <section className="landing-band" id="questions" aria-labelledby="faq-heading">
        <div className="landing-frame landing-split">
          <div className="section-heading-landing"><p className="landing-kicker"><i /> FAQ</p><h2 id="faq-heading">Good to <em>know.</em></h2></div>
          <div className="landing-faq">{questions.map(({ question, answer }) =>
            <details key={question}><summary>{question}<ChevronDown size={18} /></summary><p>{answer}</p></details>)}</div>
        </div>
      </section>

      <section className="landing-frame landing-close" aria-labelledby="landing-close-title">
        <h2 id="landing-close-title">Make the <em>first call.</em></h2>
        <p>Be the caller, hear the receptionist, and see what lands in Call History.</p>
        <button className="landing-primary" onClick={() => start(true)}>Try a simulated call <ArrowRight size={18} /></button>
      </section>
    </main>
    <footer className="landing-footer landing-frame">
      <a className="landing-brand" href="#top"><img src={mark} width="34" height="34" alt="" />CallSaathi</a>
      <div><a href="#how-it-works">Product</a><a href="#about">About</a><a href="#questions">FAQ</a><button className="landing-outline" onClick={() => start(false)}>Sign in <ArrowRight size={15} /></button></div>
    </footer>
  </div>
}
