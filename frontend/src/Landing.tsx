import { useEffect, useRef, useState } from 'react'
import {
  ArrowDown, ArrowRight, AudioLines, CalendarClock, Check, ChevronDown, Clock3,
  FileText, Mic, Phone, PhoneIncoming, Play, ShieldCheck, Square,
} from 'lucide-react'
import mark from './assets/callsaathi-mark.png'
import standardAudio from './assets/landing-standard.mp3'
import busyAudio from './assets/landing-busy.mp3'
import { CallStory } from './CallStory'
import './landing.css'
import './landing-experience.css'

const regularGreeting = 'Thanks. Who’s calling, and what would you like me to pass along?'
const busyGreeting = 'The owner is unavailable right now. I can take a short message. Who’s calling?'
const sampleMessage = 'Could you call me tomorrow at 11 about the delivery?'
const waveform = Array.from({ length: 56 }, (_, index) =>
  Math.round(7 + Math.abs(Math.sin(index * 1.79) * Math.sin(index * .36)) * 33))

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
  const showcase = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const manuallySelected = useRef(false)
  const scrollStep = useRef(0)
  const route = routes[selected]
  const Icon = route.icon

  useEffect(() => {
    const container = showcase.current
    const panel = stage.current
    if (!container || !panel) return
    const canAnimate = window.matchMedia('(prefers-reduced-motion: no-preference) and (min-height: 481px)')
    let frame = 0

    function update() {
      frame = 0
      if (!canAnimate.matches || !container || !panel) return
      const bounds = container.getBoundingClientRect()
      const distance = bounds.height - panel.offsetHeight
      if (distance <= 0) return
      const pinTop = parseFloat(window.getComputedStyle(panel).top) || 0
      const progress = Math.max(0, Math.min(1, (pinTop - bounds.top) / distance))
      const cursor = progress * routes.length
      const next = Math.min(routes.length - 1, Math.floor(cursor))
      if (next !== scrollStep.current) {
        scrollStep.current = next
        manuallySelected.current = false
        setSelected(next)
      }
      panel.style.setProperty('--route-travel', manuallySelected.current ? '1' : String(cursor - next))
      panel.style.setProperty('--route-progress', String(progress))
    }

    function queueUpdate() {
      if (!frame && canAnimate.matches) frame = window.requestAnimationFrame(update)
    }

    function syncMotion() {
      if (canAnimate.matches) queueUpdate()
      else {
        panel?.style.removeProperty('--route-travel')
        panel?.style.removeProperty('--route-progress')
      }
    }

    window.addEventListener('scroll', queueUpdate, { passive: true })
    window.addEventListener('resize', queueUpdate)
    canAnimate.addEventListener('change', syncMotion)
    queueUpdate()
    return () => {
      window.cancelAnimationFrame(frame)
      window.removeEventListener('scroll', queueUpdate)
      window.removeEventListener('resize', queueUpdate)
      canAnimate.removeEventListener('change', syncMotion)
    }
  }, [])

  function selectRoute(index: number) {
    manuallySelected.current = true
    stage.current?.style.setProperty('--route-travel', '1')
    setSelected(index)
  }

  return <div className="routing-scroll" ref={showcase}>
    <div className="routing-options routing-stage" ref={stage}>
      <div className="routing-map" aria-hidden="true" data-route={selected}>
        <div className="routing-paths"><i /><i /><i /><i /></div>
        <div className="routing-beam"><span /><i /></div>
        <div className="routing-source"><PhoneIncoming size={28} /><span>Incoming call</span></div>
        <div className="routing-destination" key={route.label}>
          <Icon size={30} /><span>{route.label}</span>
        </div>
      </div>
      <div className="routing-progress" aria-hidden="true"><span /></div>
      <div className="route-buttons" aria-label="Example call routes">
        {routes.map(({ label, icon: OptionIcon }, index) =>
          <button key={label} type="button" aria-pressed={selected === index} onClick={() => selectRoute(index)}>
            <OptionIcon size={19} /> {label}
          </button>)}
      </div>
      <div className="route-example" aria-live="polite">
        <div className="route-copy" key={route.label}>
          <h3>{route.title}</h3><p>{route.detail}</p>
          <div className="route-result"><Check size={17} /> {route.result}</div>
        </div>
      </div>
    </div>
  </div>
}

const prompts = [
  { question: 'Who called me today?', reply: 'Priya Mehta called about a delivery and asked you to call her back.' },
  { question: 'What does Priya need?', reply: 'She wants to discuss her delivery and asked for a callback.' },
  { question: 'Which callbacks are due tomorrow?', reply: 'Call Priya back tomorrow at 11:00 AM.' },
]

function JarvisPreview() {
  const [selected, setSelected] = useState(0)
  return <div className="jarvis-stage" data-scene data-reveal>
    <div className="jarvis-visual" aria-hidden="true">
      <div className="jarvis-rings" key={selected}><i /><i /><i /></div>
      <div className="jarvis-core"><Mic size={46} strokeWidth={1.45} /></div>
      <div className="jarvis-signal">{waveform.filter((_, index) => index % 2 === 0).map((height, index) =>
        <i key={index} style={{ height, animationDelay: `${index * -47}ms` }} />)}</div>
    </div>
    <div className="jarvis-interaction">
      <p className="landing-kicker">EXAMPLE QUESTIONS</p>
      <div className="jarvis-prompts" aria-label="Example questions for Jarvis">
        {prompts.map(({ question }, index) => <button type="button" key={question} aria-pressed={selected === index}
          onClick={() => setSelected(index)}>{question}</button>)}
      </div>
      <div className="jarvis-answer" aria-live="polite">
        <small>Example reply</small>
        <p key={selected}>{prompts[selected].reply}</p>
      </div>
    </div>
  </div>
}

export function Landing({ start }: { start: (simulate: boolean) => void }) {
  const content = useRef<HTMLElement>(null)

  useEffect(() => {
    if (!content.current || typeof IntersectionObserver === 'undefined' ||
        window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue
        entry.target.classList.add('landing-entered')
        observer.unobserve(entry.target)
      }
    }, { threshold: 0.12 })
    const scenes = [...content.current.querySelectorAll<HTMLElement>('[data-scene]')]
    content.current.querySelectorAll('[data-reveal]').forEach(section => observer.observe(section))
    let frame = 0

    function updateScenes() {
      frame = 0
      const height = window.innerHeight
      const views = scenes.map(scene => scene.getBoundingClientRect())
      scenes.forEach((scene, index) => {
        const view = views[index]
        if (view.bottom < 0 || view.top > height) return
        const progress = Math.min(1, Math.max(0, (height - view.top) / (height + view.height)))
        scene.style.setProperty('--scene-progress', progress.toFixed(3))
      })
    }

    function scheduleScenes() {
      if (!frame) frame = window.requestAnimationFrame(updateScenes)
    }

    window.addEventListener('scroll', scheduleScenes, { passive: true })
    window.addEventListener('resize', scheduleScenes)
    scheduleScenes()
    return () => {
      observer.disconnect()
      window.cancelAnimationFrame(frame)
      window.removeEventListener('scroll', scheduleScenes)
      window.removeEventListener('resize', scheduleScenes)
    }
  }, [])

  return <div className="call-landing" id="top">
    <header className="landing-nav landing-frame">
      <a className="landing-brand" href="#top"><img src={mark} width="39" height="39" alt="" />CallSaathi</a>
      <nav aria-label="Public navigation">
        <a href="#how-it-works">How it works</a><a href="#routing">Routing</a><a href="#jarvis">Jarvis</a><a href="#about">About</a><a href="#questions">FAQ</a>
      </nav>
      <button className="landing-outline" onClick={() => start(false)}>Sign in <ArrowRight size={16} /></button>
    </header>
    <main ref={content} className="landing-main">
      <CallStory>
        <p className="landing-kicker"><i /> AI RECEPTIONIST</p>
        <h1 id="landing-title">Miss a call.<br /><em>Keep the conversation.</em></h1>
        <p className="hero-lede">CallSaathi answers when you’re away, remembers what the caller needed, and shows you what to do next.</p>
        <div className="landing-actions">
          <button className="landing-primary" onClick={() => start(true)}>Try a simulated call <ArrowRight size={18} /></button>
          <a className="landing-text-link" href="#recording"><Play size={15} /> Hear the AI</a>
        </div>
        <a className="hero-scroll" href="#how-it-works"><ArrowDown size={17} /> Follow Priya’s call</a>
      </CallStory>

      <div className="landing-content landing-frame">
        <section className="landing-chapter outcome-chapter" aria-labelledby="handoff-heading">
          <div className="outcome-title scene-heading" data-reveal>
            <h2 id="handoff-heading">The call ends.<br /><em>The details stay.</em></h2>
            <p>What Priya said becomes a recording, a recap, and a callback you can act on.</p>
          </div>
          <div className="handoff-graphic outcome-motion" aria-hidden="true" data-scene data-reveal>
            <div className="handoff-track" />
            <span className="handoff-record"><AudioLines size={44} /><i /></span>
            <span className="handoff-recap"><FileText size={44} /><i /></span>
            <span className="handoff-task"><CalendarClock size={44} /><i /></span>
          </div>
          <div className="outcome-stage" data-scene data-reveal>
            <div className="outcome-glow" aria-hidden="true" />
            <div className="outcome-recording">
              <VoiceSample />
              <p className="landing-note">Switch on Busy mode to hear how the greeting changes when the AI takes a message.</p>
            </div>
            <div className="workspace-preview" id="recap">
              <div className="workspace-preview-top"><span><PhoneIncoming size={19} /> Priya Mehta</span><small>EXAMPLE CALL</small></div>
              <dl className="workspace-preview-grid">
                <div><dt><AudioLines size={20} /> Recording and transcript</dt><dd>“{sampleMessage}”</dd></div>
                <div><dt><FileText size={20} /> Call recap</dt><dd>Priya wants to discuss her delivery and asked for a callback.</dd></div>
                <div><dt><CalendarClock size={20} /> Follow-up</dt><dd>Call Priya back tomorrow at 11:00 AM.</dd></div>
              </dl>
            </div>
          </div>
        </section>

        <section className="landing-chapter feature-chapter" id="routing" aria-labelledby="routing-heading">
          <div className="scene-heading" data-reveal>
            <p className="landing-kicker">CALL ROUTING</p>
            <h2 id="routing-heading">Decide who <em>picks up.</em></h2>
            <p>Give family, customers, and unknown callers their own routes. Scroll through the options or pick one below.</p>
          </div>
          <RoutingOptions />
          <p className="landing-note scene-note"><Clock3 size={16} /> Busy mode applies your chosen route for one hour.</p>
        </section>

        <section className="landing-chapter feature-chapter jarvis-chapter" id="jarvis" aria-labelledby="jarvis-heading">
          <div className="scene-heading" data-reveal>
            <p className="landing-kicker">JARVIS</p>
            <h2 id="jarvis-heading">Ask your calls <em>out loud.</em></h2>
            <p>Ask about calls and tasks in your workspace. Jarvis answers aloud and listens for your next question.</p>
          </div>
          <JarvisPreview />
        </section>

        <div className="landing-chapter landing-pair landing-details">
          <section id="about" className="section-heading-landing" aria-labelledby="about-heading" data-reveal>
            <p className="landing-kicker">ABOUT CALLSAATHI</p>
            <h2 id="about-heading">For the calls <em>you can’t take.</em></h2>
            <p>Let people speak in their own words and return to the conversation when you have time.</p>
            <dl className="landing-use-cases">
              <div><dt>Businesses</dt><dd>Catch a delivery request while you’re helping another customer.</dd></div>
              <div><dt>Independent professionals</dt><dd>Keep appointments uninterrupted and review client callbacks when you’re free.</dd></div>
              <div><dt>Personal calls</dt><dd>Route family and priority contacts straight to you.</dd></div>
            </dl>
          </section>
          <section className="section-heading-landing" aria-labelledby="consent-heading" data-reveal>
            <p className="landing-kicker">RECORDING CONTROLS</p>
            <h2 id="consent-heading">The caller chooses. <em>You manage the record.</em></h2>
            <p>Both voices are saved after consent. If the caller declines or changes their mind, the app discards the call.</p>
            <dl className="landing-use-cases">
              <div><dt>Play or remove audio</dt><dd>Listen to the call from its record. Removing the audio keeps the transcript, recap, and tasks.</dd></div>
              <div><dt>Keep important calls</dt><dd>Use the workspace’s retention period or turn on Keep call history for specific contacts.</dd></div>
            </dl>
          </section>
        </div>

        <section className="landing-chapter landing-questions landing-pair" id="questions" aria-labelledby="faq-heading" data-reveal>
          <div className="section-heading-landing"><h2 id="faq-heading">Good to <em>know.</em></h2></div>
          <div className="landing-faq">{questions.map(({ question, answer }) =>
            <details key={question}><summary>{question}<ChevronDown size={18} /></summary><p>{answer}</p></details>)}</div>
        </section>

        <section className="landing-close" aria-labelledby="landing-close-title" data-reveal>
          <div>
            <h2 id="landing-close-title">Make the <em>first call.</em></h2>
            <p>Hear the receptionist and see what lands in Call History.</p>
          </div>
          <button className="landing-primary" onClick={() => start(true)}>Try a simulated call <ArrowRight size={18} /></button>
        </section>
      </div>
    </main>
    <footer className="landing-footer landing-frame">
      <a className="landing-brand" href="#top"><img src={mark} width="34" height="34" alt="" />CallSaathi</a>
      <div><a href="#how-it-works">Product</a><a href="#about">About</a><a href="#questions">FAQ</a><button className="landing-outline" onClick={() => start(false)}>Sign in <ArrowRight size={15} /></button></div>
    </footer>
  </div>
}
