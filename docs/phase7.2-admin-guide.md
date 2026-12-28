# RegReady AI — Phase 7.2 Administrator Guide

1. Sign in with an `admin` account and navigate to `/admin/voice-research`.
2. Enter an anonymous speaker label (`SPK-01`–`SPK-12`), matching split (`dev` or `held_out`), language (`en-IN`/`hi-IN`/`kn-IN`), and canonical prompt IDs from [phase7-human-recording-allocation.csv](phase7-human-recording-allocation.csv).
3. Click **Create Invitation**. Copy the **one-time raw invitation token** immediately (only its SHA-256 hash is stored server-side).
4. Monitor real-time counts (`expected`, `collected`, `valid`, `rejected`, `active`/`completed` participants).
5. Trigger **Run Human Evaluation Check** only when genuine consenting recordings are ready; volunteers cannot trigger paid Sarvam or Gemini calls.
