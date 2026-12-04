// A word with a plain-language explanation on hover or keyboard focus.

export const GLOSSARY = {
  burn: "How many times faster than allowed we are using up the error allowance. 1× is on budget; 142× is an emergency.",
  budget:
    "The small share of requests allowed to fail in 30 days. At 99.9%, that is 1 in 1,000. Using it up fast means users are hurting.",
  sev1: "SEV-1: users are affected and the error budget is burning above a page threshold. Someone is woken up.",
  sev2: "SEV-2: the problem stays inside one part (one pod, the canary, one route). Watched, but nobody is paged.",
  sev3: "SEV-3: something looks wrong, but users see no measurable impact.",
  unattributed: "Something is failing, but the evidence does not point to one cause, so a person reviews it.",
  page: "PAGE means the alarm fires and the on-call engineer is called.",
  canary: "A new version that gets a small share of traffic first, to test it before everyone gets it.",
  rollback: "Put a setting back to its previous value.",
  escalate: "Stop acting automatically and hand the incident, with its evidence, to the team that owns it.",
  uservisible: "Failures real users saw, after removing requests that do not count (canary tests, rate-limit rejections, retries).",
  raw: "Every failed request, before removing the ones that do not count against users.",
  internal: "Failures counted inside the mesh, including retried attempts. Usually higher than what users see.",
  amplification: "How many attempts each failed request turned into. 3× means one failure was tried three times.",
  idempotent: "Safe to repeat: doing it twice has the same effect as doing it once.",
  replay: "Sending the same request again. The tool recognises it and does not apply the fix a second time.",
  verify: "Re-check the user-visible error rate after the fix. Only a recovered rate allows closing.",
  aihistory: "Every model answer, rejection and operator correction is saved in the audit log, so it survives a restart.",
  scope: "How far the problem reaches: one replica, one route, one service, or more.",
};

export default function Term({ k, children }) {
  const text = GLOSSARY[k];
  if (!text) return children;
  return (
    <span className="term" tabIndex={0}>
      {children}
      <span className="term-tip" role="tooltip">
        {text}
      </span>
    </span>
  );
}
