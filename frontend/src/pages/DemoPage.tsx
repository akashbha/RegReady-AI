import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowRight, CheckCircle2 } from "lucide-react";
import { Brand } from "./LandingPage";
import { useAppState } from "@/context/AppStateContext";

export function DemoPage() {
  const { selectedLanguage, authToken } = useAppState();
  const [params] = useSearchParams();
  const initial = params.get("staff") || "";
  const [staff, setStaff] = useState(/^[1-9]\d{0,4}$/.test(initial) ? initial : "8");
  const [step, setStep] = useState(0);
  const [checked, setChecked] = useState<string[]>([]);
  const documents = ["Business address record", "Annual turnover summary"];
  if (Number(staff) >= 10) documents.push("Employee list");
  const missing = documents.filter((item) => !checked.includes(item));
  return (
    <div className="rg-public rg-account">
      <header>
        <Brand />
        <Link to="/workspace">Voice workspace</Link>
      </header>
      <main className="rg-panel rg-demo">
        <span className="rg-kicker">Bakery demo · Step {step + 1} of 3</span>
        <h1>{["Check the business details", "Build your checklist", "Review your next step"][step]}</h1>
        <p>
          Training example only. These invented rules illustrate the workflow. Nothing is filed or saved.
        </p>
        {step === 0 ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              setStep(1);
            }}
          >
            <blockquote lang={selectedLanguage}>
              {selectedLanguage === "hi-IN"
                ? "मेरी बेकरी में आठ कर्मचारी हैं। सालाना टर्नओवर 42 लाख रुपये है।"
                : selectedLanguage === "kn-IN"
                  ? "ನನ್ನ ಬೇಕರಿಯಲ್ಲಿ ಎಂಟು ಉದ್ಯೋಗಿಗಳಿದ್ದಾರೆ. ವಾರ್ಷಿಕ ವಹಿವಾಟು 42 ಲಕ್ಷ ರೂಪಾಯಿ."
                  : "“I run a bakery with eight employees. Our turnover is ₹42 lakh a year.”"}
            </blockquote>
            <label>
              Employees
              <input
                type="number"
                required
                min="1"
                max="99999"
                value={staff}
                onChange={(e) => setStaff(e.target.value)}
              />
            </label>
            <p>Try changing 8 to 12 to see the checklist change.</p>
            <button className="rg-cta">
              See sample checklist <ArrowRight size={18} />
            </button>
          </form>
        ) : (
          <>
            <strong>
              Bakery · {staff} {staff === "1" ? "employee" : "employees"} · ₹42 lakh turnover
            </strong>
            {step === 1 ? (
              <>
                <p>
                  Mark the documents you have. This demo adds an employee list at 10 or more employees.
                </p>
                {documents.map((item) => (
                  <label key={item} className="rg-option">
                    <input
                      type="checkbox"
                      checked={checked.includes(item)}
                      onChange={(e) =>
                        setChecked(
                          e.target.checked ? [...checked, item] : checked.filter((x) => x !== item),
                        )
                      }
                    />
                    {item}
                  </label>
                ))}
                <button className="rg-cta" onClick={() => setStep(2)}>
                  Review progress <ArrowRight size={18} />
                </button>
              </>
            ) : (
              <>
                <strong>
                  {documents.length - missing.length} of {documents.length} sample documents selected
                </strong>
                <div className="rg-info">
                  {missing.length ? (
                    "Still needed — " + missing.join(", ")
                  ) : (
                    <span className="rg-row">
                      <CheckCircle2 size={18} />
                      All sample items selected. Ready to review.
                    </span>
                  )}
                </div>
                <Link className="rg-cta" to={authToken ? "/dashboard" : "/signup"}>
                  {authToken ? "Go to dashboard" : "Create account"}
                </Link>
              </>
            )}
            <button className="rg-back" onClick={() => setStep(step - 1)}>
              Back
            </button>
          </>
        )}
      </main>
    </div>
  );
}
