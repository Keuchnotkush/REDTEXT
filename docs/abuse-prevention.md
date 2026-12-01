# Abuse prevention — an honest accounting

Redtext generates offensive social-engineering content (phishing, smishing,
vishing, physical pretexts, recon and C2 plans). That capability can be misused.
This document states plainly what the project does about that, and — more
importantly — what it **cannot** do.

## The one claim we will not make

> Redtext does not and cannot prevent abuse.

Redtext is free software under the **GPLv3**. Anyone may download it, read every
line, delete any check they dislike, and run the result. The authorization gate
described below lives in
[`redtext_generator/engagement/gate.py`](../redtext_generator/engagement/gate.py).
A person who wants to generate phishing content without authorization can remove
that file — or the two lines that call it — in under a minute. We know this. We
are not going to pretend otherwise, and we ask that downstream descriptions of
Redtext not pretend otherwise either.

So the gate is **not** a security boundary. It is a *workflow control*: it keeps
an **authorized operator** honest, and it makes the authorized path the path of
least resistance.

## What the gate actually does

Scenario generation refuses to run unless the operator supplies a **valid Rules
of Engagement (RoE)**:

```console
$ redtext-gen phishing --industry finance
  ⛔ Generation refused.

  Generation is gated on a valid Rules of Engagement (RoE).
  Supply one with --roe <path> or the REDTEXT_ROE environment variable.
  ...
```

Provide one with the `--roe <path>` flag or the `REDTEXT_ROE` environment
variable:

```console
$ redtext-gen phishing --industry finance --roe engagement.json
```

"Valid" is deliberately **more than non-empty fields**. Per
[`roe.py`](../redtext_generator/engagement/roe.py), a valid RoE requires:

- a named **signatory with stated authority** to authorize the work (a name and
  title alone do not establish that this person *may* commission it);
- an explicit **in-scope description** and an **out-of-scope / no-go list**;
- at least one authorized **time window**;
- an **abort path** — emergency-stop contacts *and* abort conditions;
- a stated **data jurisdiction**.

An RoE missing any of these is rejected with every problem listed at once, so
the operator fixes it in one pass rather than one error per attempt.

### Which commands are gated

Gated (they produce offensive artifacts): `phishing`, `smishing`, `quishing`,
`vishing`, `physical`, `recon`, `c2`, `full`, `phase`, `interactive`, and
`gophish push`.

Not gated: `list`, `defense` (blue-team playbooks), and the read-only / setup
GoPhish subcommands (`setup`, `templates`, `status`). Defending does not require
an engagement authorization.

## Why bother, if it is strippable?

Because the threat model that matters here is **not** "a malicious stranger who
will patch out the check." That person has a hundred other tools and is not
stopped by anything we could ship. The people the gate serves are:

1. **Authorized operators**, who get a single enforced habit: capture the RoE
   *before* generating, every time. The RoE then feeds the evidence log and the
   authorization artifacts (get-out-of-jail letter, authorization-to-operate).
2. **The accountability trail.** Generation under Redtext is tied to a concrete,
   named authorization. "I ran it without an RoE" is no longer an accident; it
   is a removed safety and a deliberate act.
3. **Honest reviewers and adopters**, who can see exactly where the line is and
   that the project is not overselling a technical control it does not have.

That is the whole claim. It is a discipline and a paper trail for people acting
in good faith — not a lock, and we will not call it one.

## If you believe you have found a bypass

There is nothing to bypass: the gate is cooperative, not adversarial, and its
removability is documented above by design. Genuine security issues in Redtext
(for example, a crash that leaks data, or a dependency vulnerability) belong in
[`SECURITY.md`](../SECURITY.md).
