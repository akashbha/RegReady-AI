import { Check } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";
import { cn } from "@/lib/utils";

export function LanguagePage() {
  const { languages, selectedLanguage, switchLanguage, providerStatus, servicesHealth } =
    useAppState();
  const speechService =
    providerStatus?.speech || servicesHealth?.services.find((s) => s.service_name === "speech");

  return (
    <div className="space-y-6">
      <Alert variant="neutral">
        <p className="font-medium text-ink">Multilingual voice and text selection</p>
        <p className="mt-1 text-ink-muted">
          Selected language applies to VaaniEngine voice capture, playback prompts, and text
          fallback. Speech adapter status:{" "}
          <span className="font-semibold text-ink">
            {speechService ? speechService.status : "unknown"}
          </span>
          .
        </p>
      </Alert>

      <Card>
        <CardHeader>
          <CardTitle>Supported Indian languages</CardTitle>
          <CardDescription>
            Choose the language the MSME business owner prefers. You can switch languages mid-session
            without losing confirmed business facts.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div
            role="radiogroup"
            aria-label="Preferred interaction language"
            className="grid gap-3 sm:grid-cols-2"
          >
            {languages.map((lang) => {
              const selected = lang.code === selectedLanguage;
              return (
                <button
                  key={lang.code}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  onClick={() => void switchLanguage(lang.code)}
                  className={cn(
                    "flex min-h-[68px] items-center justify-between rounded-lg border px-4 py-3 text-left transition-colors",
                    selected
                      ? "border-forest bg-forest-soft/50 text-ink"
                      : "border-hairline bg-paper text-ink hover:bg-sage",
                  )}
                >
                  <div>
                    <p className="text-sm font-semibold">{lang.display_name}</p>
                    <p className="mt-0.5 text-sm text-ink-muted">{lang.native_name}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant="neutral" className="font-mono">
                      {lang.code}
                    </Badge>
                    {selected && (
                      <span className="flex h-6 w-6 items-center justify-center rounded-full bg-forest text-white">
                        <Check className="h-3.5 w-3.5" />
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
