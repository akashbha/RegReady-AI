import { Link, useNavigate } from "react-router-dom";
import { testerMode } from "@/lib/accounts";
import { useState } from "react";
import { ArrowRight, ArrowLeft, Check, Mic, PencilLine, ShieldCheck } from "lucide-react";

const examples = {
  "en-IN": {
    title: "Tell me about your business",
    example: "I run a bakery with eight employees. Our annual turnover is ₹42 lakh.",
    business: "Bakery",
  },
  "hi-IN": {
    title: "अपने व्यवसाय के बारे में बताइए",
    example: "मेरी बेकरी में आठ कर्मचारी हैं। हमारा सालाना टर्नओवर 42 लाख रुपये है।",
    business: "बेकरी",
  },
  "kn-IN": {
    title: "ನಿಮ್ಮ ವ್ಯವಹಾರದ ಬಗ್ಗೆ ತಿಳಿಸಿ",
    example: "ನನ್ನ ಬೇಕರಿಯಲ್ಲಿ ಎಂಟು ಉದ್ಯೋಗಿಗಳಿದ್ದಾರೆ. ನಮ್ಮ ವಾರ್ಷಿಕ ವಹಿವಾಟು 42 ಲಕ್ಷ ರೂಪಾಯಿ.",
    business: "ಬೇಕರಿ",
  },
};

export function AssistantWelcome({ language, signedIn }: { language: string; signedIn: boolean }) {
  const [step, setStep] = useState(0);
  const [employees, setEmployees] = useState("8");
  const sample = examples[language as keyof typeof examples] ?? examples["en-IN"];
  const navigate = useNavigate();
  const begin = () => {
    if (!testerMode) return navigate("/login");
    const panel = document.querySelector<HTMLDetailsElement>("#session-access");
    if (panel) {
      panel.open = true;
      panel.scrollIntoView({ block: "center" });
      document.getElementById("session-token")?.focus();
    }
  };

  return (
    <>
      <div className="rr-intro">
        <div className="rr-wave" aria-hidden="true">
          {Array.from({ length: 65 }, (_, i) => (
            <i key={i} style={{height: 4 + Math.abs(Math.sin(i * 0.76) * Math.cos(i * 0.21)) * 72}} />
          ))}
        </div>
        <div className="rr-orb" aria-hidden="true"><Mic size={39} strokeWidth={1.8}/></div>
        <h2 lang={language}>{sample.title}</h2>
        <p>Speak or type in English, Hindi or Kannada. Review your details before checking which documents you need.</p>
        <div className="rr-actions">
          {signedIn ? <p>Choose a case above or create one to start.</p> :
            <button className="rr-primary" onClick={begin}>{testerMode ? "Start with a test account" : "Sign in to start"} <ArrowRight size={17}/></button>}
          <button className="rr-secondary" onClick={() => {
            setStep(1);
            document.getElementById("sample-heading")?.focus();
          }}><PencilLine size={17}/>Try an example</button>
        </div>
      </div>
      <section className="rr-example" aria-labelledby="sample-heading">
        <h2 id="sample-heading" tabIndex={-1}>{step ? "Practice with a bakery" : "How it works"}</h2>
        {step === 0 ? <ol>
          <li><b>01</b><strong>Describe your business</strong>Share what you do and how many people you employ.</li>
          <li><b>02</b><strong>Check the details</strong>Correct any names, numbers or dates before confirming.</li>
          <li><b>03</b><strong>Review requirements</strong>See your checklist, missing documents and next steps.</li>
        </ol> : <div aria-live="polite" className="space-y-4">
          <p className="text-sm text-slate-600">Fictional example only. No microphone, AI processing or saved data.</p>
          <blockquote lang={language}>“{sample.example}”</blockquote>
          {step === 1 ? <form onSubmit={e => { e.preventDefault(); setStep(2); }}>
            <label htmlFor="practice-staff">Check or edit the employee count</label>
            <input id="practice-staff" required type="number" min="1" max="99999" value={employees}
              onChange={e => setEmployees(e.target.value)} />
            <button className="rr-primary">Review example <ArrowRight size={16}/></button>
          </form> : <p className="flex flex-wrap items-center gap-2"><Check size={18}/> {sample.business} · {employees} {Number(employees) === 1 ? "employee" : "employees"} · ₹42 lakh annual turnover</p>}
          {step === 2 && <Link to={"/demo?staff="+employees} className="rg-row text-emerald-800 font-semibold">Explore the sample checklist <ArrowRight size={16}/></Link>}
          <button className="rr-back" onClick={() => {setStep(0); setEmployees("8");}}><ArrowLeft size={15}/> Exit example</button>
        </div>}
        <footer><ShieldCheck size={17}/> Use fictional details only. This prototype cannot submit applications or issue approvals.</footer>
      </section>
    </>
  );
}
