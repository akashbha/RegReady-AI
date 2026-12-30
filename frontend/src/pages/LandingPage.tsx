import { Link } from "react-router-dom";
import {
  ArrowRight,
  Check,
  FileCheck2,
  Mic,
  ListChecks,
  MessageCircle,
  ShieldCheck,
  Store,
} from "lucide-react";
import { useAppState } from "@/context/AppStateContext";

export const Brand = () => (
  <Link className="rr-brand" to="/">
    <img alt="" width="38" height="38" src="/mark.svg" />
    <span>
      RegReady <b>AI</b>
    </span>
  </Link>
);

const sample = [
  ["English", "I run a bakery in Bengaluru with eight employees."],
  ["हिन्दी", "मैं बेंगलुरु में आठ कर्मचारियों के साथ एक बेकरी चलाती हूँ।"],
  ["ಕನ್ನಡ", "ನಾನು ಬೆಂಗಳೂರಿನಲ್ಲಿ ಎಂಟು ಉದ್ಯೋಗಿಗಳೊಂದಿಗೆ ಬೇಕರಿ ನಡೆಸುತ್ತೇನೆ."],
];

export function LandingPage() {
  const { authToken, selectedLanguage, setSelectedLanguage } = useAppState();
  const lang = Math.max(0, ["en-IN", "hi-IN", "kn-IN"].indexOf(selectedLanguage));
  return (
    <div className="rg-public">
      <header>
        <Brand />
        <nav>
          <a href="#guide">How it works</a>
          {!authToken && <Link to="/login">Sign in</Link>}
          <Link className="rg-cta" to={authToken ? "/dashboard" : "/signup"}>
            {authToken ? "Dashboard" : "Get started"} <ArrowRight size={16} />
          </Link>
        </nav>
      </header>
      <main>
        <section className="rg-hero">
          <div>
            <span className="rg-kicker">
              <Store size={17} />
              For small businesses in India
            </span>
            <h1>
              Know what your business <em>needs next.</em>
            </h1>
            <p>
              Describe your business in your own words. Check the details, see which documents are
              missing and prepare for review.
            </p>
            <div className="rg-row">
              <Link className="rg-cta" to="/demo">
                Try the bakery demo <ArrowRight size={18} />
              </Link>
              <Link className="rg-cta rg-light" to={authToken ? "/dashboard" : "/login"}>
                {authToken ? "Open dashboard" : "Sign in"}
              </Link>
            </div>
            <small>
              <ShieldCheck size={17} />
              Synthetic prototype · No official filings or approvals
            </small>
          </div>
          <div className="rg-scene">
            <div className="rg-ring" />
            <div className="rg-sheet">
              <div className="rg-row">
                <div className="rg-mic">
                  <Mic size={23} />
                </div>
                <div>
                  <strong>Voice assistant</strong>
                  <small>Sample conversation</small>
                </div>
              </div>
              <div className="rg-wave" aria-hidden="true">
                {Array.from({ length: 51 }, (_, i) => (
                  <i
                    key={i}
                    style={{ height: 5 + Math.abs(Math.sin(i * 0.63) * Math.cos(i * 0.125)) * 44 }}
                  />
                ))}
              </div>
              <blockquote lang={selectedLanguage} aria-live="polite">
                “{sample[lang][1]}”
              </blockquote>
              <div className="rg-tabs" role="group" aria-label="Example language">
                {sample.map(([title], i) => (
                  <button
                    key={title}
                    aria-pressed={lang === i}
                    onClick={() => setSelectedLanguage(["en-IN", "hi-IN", "kn-IN"][i])}
                  >
                    {title}
                  </button>
                ))}
              </div>
            </div>
            <div className="rg-ticket">
              <div className="rg-row">
                <Check size={19} />
                Business details
              </div>
              <strong>Bakery · 8 employees</strong>
              <span>Bengaluru, Karnataka</span>
            </div>
          </div>
        </section>
        <section id="guide">
          <h2>From a conversation to a checklist</h2>
          <div className="rg-cards">
            <article>
              <MessageCircle />
              <h3>Speak or type</h3>
              <p>Use English, Hindi or Kannada to describe your business.</p>
            </article>
            <article>
              <ListChecks />
              <h3>Confirm your details</h3>
              <p>Check employee counts, turnover and dates before you continue.</p>
            </article>
            <article>
              <FileCheck2 />
              <h3>See what’s missing</h3>
              <p>Review the sample requirements and find documents that need attention.</p>
            </article>
          </div>
        </section>
      </main>
      <footer>RegReady AI · Educational prototype. Use fictional business details only.</footer>
    </div>
  );
}
