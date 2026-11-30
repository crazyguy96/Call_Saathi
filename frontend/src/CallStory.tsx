import { useEffect, useRef, type ReactNode } from 'react'
import { ArrowDown, AudioLines, CalendarClock, FileText, PhoneIncoming, ShieldCheck } from 'lucide-react'
import './call-story.css'

const stages = [
  {
    anchor: 'call-incoming',
    label: 'Incoming call',
    title: 'It starts with a ring.',
    detail: 'Priya calls about a delivery while you’re with another customer. Your routing rules decide whether to ring you, hand the call to the AI, take a message, or block it.',
    screen: 'Priya Mehta',
    screenNote: 'Calling about a delivery',
    icon: PhoneIncoming,
  },
  {
    anchor: 'call-answered',
    label: 'AI answers',
    title: 'The call keeps moving.',
    detail: 'CallSaathi introduces itself, asks for permission to record, and listens. It asks for missing details such as a name or callback time, then saves both sides of the conversation after consent.',
    screen: 'Listening to Priya',
    screenNote: 'Recording after consent',
    icon: AudioLines,
  },
  {
    anchor: 'call-follow-up',
    label: 'Follow-up saved',
    title: 'You know what to do next.',
    detail: 'Priya asks you to call tomorrow at 11:00 AM. The recap explains why she called, the recording preserves what she said, and the callback appears in your tasks.',
    screen: 'Call Priya back',
    screenNote: 'Tomorrow · 11:00 AM',
    icon: CalendarClock,
  },
] as const

const signal = [7, 11, 18, 10, 25, 18, 31, 14, 22, 11, 26, 17, 28, 9, 16, 8, 12]

export function CallStory({ children }: { children: ReactNode }) {
  const story = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const element = story.current
    if (!element) return
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
    const narrow = window.matchMedia('(max-width: 680px)')
    const intro = element.querySelector<HTMLElement>('.story-intro')
    const steps = Array.from(element.querySelectorAll<HTMLElement>('.story-step'))
    let frame = 0

    function update() {
      frame = 0
      if (!element || reduced.matches) return
      const trigger = window.innerHeight * (narrow.matches ? .65 : .52)
      const positions = steps.map(step => step.getBoundingClientRect().top)
      const active = positions.filter(top => top <= trigger).length - 1
      const start = intro?.getBoundingClientRect().top ?? positions[0]
      const progress = Math.max(0, Math.min(1, -start / Math.max(1, positions[2] - start - trigger)))
      const phase = String(Math.max(0, active))
      if (element.dataset.active !== phase) element.dataset.active = phase
      element.style.setProperty('--story-progress', progress.toFixed(3))
    }

    function schedule() {
      if (!frame && !reduced.matches) frame = window.requestAnimationFrame(update)
    }

    function syncPreference() {
      if (!element) return
      if (reduced.matches) {
        element.dataset.active = '0'
        element.style.removeProperty('--story-progress')
      } else schedule()
    }

    const dimensions = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(schedule)
    dimensions?.observe(element)
    window.addEventListener('scroll', schedule, { passive: true })
    window.addEventListener('resize', schedule)
    reduced.addEventListener('change', syncPreference)
    schedule()
    return () => {
      window.cancelAnimationFrame(frame)
      dimensions?.disconnect()
      window.removeEventListener('scroll', schedule)
      window.removeEventListener('resize', schedule)
      reduced.removeEventListener('change', syncPreference)
    }
  }, [])

  return <div ref={story} className="call-story landing-frame" data-active="0">
    <section className="story-intro" aria-labelledby="landing-title">{children}</section>
    <div className="story-visual">
      <div className="story-lens" aria-hidden="true">
        <div className="story-glow" />
        <div className="story-orbits"><i /><i /><i /></div>
        <div className="story-phone-motion">
          <div className="story-phone">
            <span className="story-phone-slot" />
            {stages.map(({ label, screen, screenNote, icon: Icon }, index) => (
              <div className="story-screen" key={label} data-screen={index}>
                <span className="story-phone-icon"><Icon size={38} strokeWidth={1.55} /></span>
                <small>{label}</small><strong>{screen}</strong><span>{screenNote}</span>
                {index === 1 && <div className="story-wave">{signal.map((height, bar) =>
                  <i key={bar} style={{ height, animationDelay: `${bar * -61}ms` }} />)}</div>}
              </div>
            ))}
          </div>
          <div className="story-float story-float-in"><PhoneIncoming size={19} /><span>Incoming call<strong>Priya Mehta</strong></span></div>
          <div className="story-float story-float-live"><ShieldCheck size={19} /><span>Call in progress<strong>Consent given</strong></span></div>
          <div className="story-float story-float-recap"><FileText size={19} /><span>Call recap<strong>Delivery enquiry</strong></span></div>
          <div className="story-float story-float-task"><CalendarClock size={19} /><span>Next action<strong>Callback · 11:00 AM</strong></span></div>
        </div>
      </div>
      <nav className="story-meter" aria-label="Jump to a call stage">
        {stages.map(({ anchor, label }) => <a key={anchor} href={'#' + anchor}>{label}</a>)}
      </nav>
    </div>
    <section className="story-steps" id="how-it-works" aria-labelledby="flow-heading">
      <h2 className="story-chapter-label" id="flow-heading">From first ring to next step</h2>
      {stages.map(({ anchor, label, title, detail, icon: Icon }, index) => (
        <article className="story-step" id={anchor} key={label}>
          <div className="story-step-copy">
            <p className="landing-kicker"><Icon size={17} /> {label}</p>
            <h3>{title}</h3>
            <p>{detail}</p>
            {index === 1 && <a className="landing-text-link" href="#recording">Hear the greeting <ArrowDown size={15} /></a>}
            {index === 2 && <a className="landing-text-link" href="#handoff-heading">See what’s saved <ArrowDown size={15} /></a>}
          </div>
        </article>
      ))}
    </section>
  </div>
}
