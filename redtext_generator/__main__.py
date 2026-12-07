#!/usr/bin/env python3
"""
Redtext Generator CLI
Social Engineering Scenario Builder for Authorized Red Team Operations
"""

import argparse
import os
import random
import sys
import uuid

from .defense import build_defense_playbook
from .engagement.evidence import EvidenceLog, content_digest
from .engagement.gate import (
    RoEGateError,
    enforce_countersignature,
    load_authorized_roe,
)
from .formatters import (
    Colors,
    _c,
    export_html,
    export_json,
    export_markdown,
    export_report,
    format_c2_scenario,
    format_defense_playbook,
    format_full_scenario,
    format_phishing_email,
    format_physical_pretext,
    format_quishing_scenario,
    format_recon_plan,
    format_smishing_message,
    format_vishing_script,
    loading_animation,
)
from .generator import RedtextGenerator
from .locales import SUPPORTED_LANGUAGES
from .mitre import ATTACK_PHASES, get_phase_scenario_type
from .templates import INDUSTRIES, PERSONAS, PSYCH_PRINCIPLES, URGENCY_TRIGGERS

SCENARIO_TYPES = [
    ("phishing",  "Phishing Email",          "generate_phishing_email",    format_phishing_email),
    ("smishing",  "Smishing (SMS) Message",  "generate_smishing_message",  format_smishing_message),
    ("quishing",  "QR Code Phishing",        "generate_quishing_scenario", format_quishing_scenario),
    ("vishing",   "Vishing Call Script",      "generate_vishing_script",    format_vishing_script),
    ("physical",  "Physical Access Pretext",  "generate_physical_pretext",  format_physical_pretext),
    ("recon",     "Reconnaissance Plan",      "generate_recon_plan",        format_recon_plan),
    ("c2",        "C2 Channel Plan",          "generate_c2_scenario",       format_c2_scenario),
    ("full",      "Full Attack Scenario",     "generate_full_scenario",     format_full_scenario),
]


BANNER = f"""
{Colors.RED}{Colors.BOLD}  ┌─────────────────────────────────────────────────────────────┐
  │                                                             │
  │   ██████  ███████ ██████  ████████ ███████ ██   ██ ████████ │
  │   ██   ██ ██      ██   ██    ██    ██       ██ ██     ██    │
  │   ██████  █████   ██   ██    ██    █████     ███      ██    │
  │   ██   ██ ██      ██   ██    ██    ██       ██ ██     ██    │
  │   ██   ██ ███████ ██████     ██    ███████ ██   ██    ██    │
  │                                                             │{Colors.RESET}
{Colors.YELLOW}  │              ██████  ███████ ███    ██                      │
  │             ██       ██      ████   ██                      │
  │             ██   ███ █████   ██ ██  ██                      │
  │             ██    ██ ██      ██  ██ ██                      │
  │              ██████  ███████ ██   ████                      │{Colors.RESET}
{Colors.RED}{Colors.BOLD}  └─────────────────────────────────────────────────────────────┘{Colors.RESET}

  {Colors.RED}┌──────────────────────────────────────────────────────┐{Colors.RESET}
  {Colors.RED}│{Colors.RESET} {Colors.DIM}>{Colors.RESET} {Colors.BOLD}SOCIAL ENGINEERING SCENARIO BUILDER{Colors.RESET}                 {Colors.RED}│{Colors.RESET}
  {Colors.RED}│{Colors.RESET}                                                      {Colors.RED}│{Colors.RESET}
  {Colors.RED}│{Colors.RESET}   {Colors.DIM}[01]{Colors.RESET} Phishing Emails    {Colors.DIM}[04]{Colors.RESET} Vishing Scripts      {Colors.RED}│{Colors.RESET}
  {Colors.RED}│{Colors.RESET}   {Colors.DIM}[02]{Colors.RESET} SMS / Smishing     {Colors.DIM}[05]{Colors.RESET} Physical Pretexts    {Colors.RED}│{Colors.RESET}
  {Colors.RED}│{Colors.RESET}   {Colors.DIM}[03]{Colors.RESET} QR / Quishing      {Colors.DIM}[06]{Colors.RESET} Full Attack Chain    {Colors.RED}│{Colors.RESET}
  {Colors.RED}│{Colors.RESET}                                                      {Colors.RED}│{Colors.RESET}
  {Colors.RED}│{Colors.RESET}   {Colors.YELLOW}"The best social engineer is the one you{Colors.RESET}       {Colors.RED}│{Colors.RESET}
  {Colors.RED}│{Colors.RESET}   {Colors.YELLOW} never knew was there."{Colors.RESET}  {Colors.DIM}-- Kevin Mitnick{Colors.RESET}       {Colors.RED}│{Colors.RESET}
  {Colors.RED}└──────────────────────────────────────────────────────┘{Colors.RESET}
  {Colors.DIM}  v2.2.0 | @keuchnotkush | authorized use only{Colors.RESET}
"""

DISCLAIMER = f"""
{Colors.RED}{Colors.BOLD}  ⚠  DISCLAIMER  ⚠  {Colors.RESET}

{Colors.YELLOW}  This tool is designed for AUTHORIZED red team operations,
  security awareness training, and penetration testing ONLY.

  Unauthorized use of social engineering techniques is ILLEGAL
  and UNETHICAL. Always obtain written authorization before
  conducting any social engineering engagement.

  The authors assume NO liability for misuse of this tool.{Colors.RESET}
"""


def _enforce_roe_gate(args, vector=None):
    """Gate generation on a valid RoE (issues #36, #42).

    Returns ``(roe, signer)``: the validated RulesOfEngagement and the verified
    countersignature signer (``None`` unless --require-countersignature is set).
    Prints the refusal to stderr and exits non-zero on any gate failure — RoE
    validity, active time window, vector scope, or a required-but-invalid
    countersignature. This is a workflow control, not abuse prevention (GPLv3 —
    strippable); see docs/abuse-prevention.md.
    """
    try:
        roe = load_authorized_roe(args, vector=vector)
        signer = enforce_countersignature(args, roe)
        return roe, signer
    except RoEGateError as exc:
        print(_c(f"\n  ⛔ Generation refused.\n\n  {exc}\n", Colors.RED),
              file=sys.stderr)
        sys.exit(2)


EVIDENCE_LOG_ENV_VAR = "REDTEXT_EVIDENCE_LOG"


def _resolve_evidence_log_path(args):
    """Return the evidence-log path from ``--evidence-log`` or the env var, or None."""
    path = getattr(args, "evidence_log", None)
    if path:
        return path
    return os.environ.get(EVIDENCE_LOG_ENV_VAR) or None


def _record_generation(args, roe, vector, data, signer=None):
    """Append a ``generate`` provenance entry to the configured evidence log.

    Opt-in: records only when a log is configured (``--evidence-log`` or
    ``$REDTEXT_EVIDENCE_LOG``). The entry carries the run id, the vector, a
    content *digest* (not the content), the engagement identity, and the
    verified countersignature signer (``None`` unless the policy required one),
    so it proves what was generated under which authorization without storing
    the scenario itself. Called only after the gate passed and ``data`` exists —
    i.e. an authorized generation actually happened (ADR 0002).
    """
    path = _resolve_evidence_log_path(args)
    if not path:
        return
    run_id = getattr(args, "run_id", None) or uuid.uuid4().hex
    entry = EvidenceLog(path).append(
        event="generate",
        run_id=run_id,
        payload={
            "vector": vector,
            "content_digest": content_digest(data),
            "client": roe.client_name,
            "engagement": roe.engagement_name,
            "countersigned_by": signer,
        },
    )
    print(_c(
        f"\n  ✓ Evidence #{entry.seq} recorded (run {run_id}) → {path}",
        Colors.YELLOW,
    ))


def cmd_verify(args):
    """Verify a hash-chained evidence log and report its integrity.

    Read-only audit: no RoE gate, no generation. Exit 0 when the chain is
    intact, 1 when a break is detected, 2 when the log cannot be read — so the
    verdict is scriptable.
    """
    from .engagement.evidence import EvidenceTamperError

    path = args.evidence_log_path
    if not os.path.exists(path):
        print(_c(f"  ✗ No evidence log at {path}", Colors.RED), file=sys.stderr)
        sys.exit(2)

    log = EvidenceLog(path)
    try:
        log.verify()
    except EvidenceTamperError as exc:
        seq = "?" if exc.seq is None else exc.seq
        print(_c(
            f"  ✗ Evidence log TAMPERED — chain break at entry {seq}: {exc}",
            Colors.RED,
        ), file=sys.stderr)
        sys.exit(1)

    count = len(log.entries())
    print(_c(f"  ✓ Evidence log intact — {count} entries verified.", Colors.GREEN))


def cmd_destroy(args):
    """Destroy engagement data past its RoE retention policy (issue #38).

    Dry-run by default: prints what is past retention and would be deleted;
    deletes only with --execute. Exits 2 when the RoE or manifest cannot be
    used (no policy, unreadable files, unknown data class).
    """
    import json

    from .engagement.retention import destroy, items_from_manifest
    from .engagement.roe import RulesOfEngagement

    try:
        roe = RulesOfEngagement.load(args.roe)
    except (OSError, ValueError, KeyError) as exc:
        print(_c(f"  ✗ RoE could not be read ({args.roe}): {exc}", Colors.RED),
              file=sys.stderr)
        sys.exit(2)

    if roe.retention is None:
        print(_c(
            "  ✗ This RoE has no retention policy; nothing governs destruction.\n"
            "    Add a RetentionPolicy to the RoE first.", Colors.RED),
            file=sys.stderr)
        sys.exit(2)

    try:
        with open(args.manifest, encoding="utf-8") as fh:
            items = items_from_manifest(json.load(fh))
    except (OSError, ValueError, KeyError) as exc:
        print(_c(f"  ✗ Manifest could not be read ({args.manifest}): {exc}",
                 Colors.RED), file=sys.stderr)
        sys.exit(2)

    try:
        result = destroy(
            roe.retention, items,
            execute=args.execute,
            evidence_log=args.evidence_log,
            run_id=args.run_id,
        )
    except ValueError as exc:  # unknown data class, tz mismatch
        print(_c(f"  ✗ Refusing to destroy: {exc}", Colors.RED), file=sys.stderr)
        sys.exit(2)

    due = result.plan.due
    if not args.execute:
        print(_c(f"\n  DRY RUN — {len(due)} item(s) past retention, "
                 f"{len(result.plan.kept)} kept. Nothing deleted.", Colors.YELLOW))
        for item in due:
            print(f"    would destroy  [{item.data_class}]  {item.path}")
        if due:
            print(_c("\n  Re-run with --execute to delete these.", Colors.DIM))
        return

    print(_c(f"\n  ✓ Destroyed {len(result.destroyed)} item(s) "
             f"(method: {result.method}).", Colors.GREEN))
    for path in result.destroyed:
        print(f"    destroyed  {path}")
    for path in result.missing:
        print(_c(f"    already gone  {path}", Colors.DIM))
    if args.evidence_log and result.destroyed:
        print(_c(f"  ✓ Recorded a 'destroy' entry → {args.evidence_log}",
                 Colors.YELLOW))


def _menu_prompt(title, options):
    """Display a numbered menu and return the selected index (0-based)."""
    print(_c(f"\n  {title}:", Colors.BOLD + Colors.CYAN))
    for i, label in enumerate(options, 1):
        print(f"    {_c(str(i), Colors.YELLOW)}. {label}")
    while True:
        choice = input(_c("\n  > ", Colors.GREEN)).strip()
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            return int(choice) - 1
        print(_c("    Invalid choice. Try again.", Colors.RED))


def _text_prompt(label, default):
    """Prompt for text input with a default value."""
    val = input(_c(f"\n  {label} [{default}]: ", Colors.GREEN)).strip()
    return val if val else default


def _interactive_header():
    """Print a compact header for interactive mode."""
    print(_c("\n  ╔══════════════════════════════════════════╗", Colors.RED))
    print(_c("  ║", Colors.RED) + _c("  REDTEXT Interactive Builder  ", Colors.BOLD) + _c("          ║", Colors.RED))
    print(_c("  ╚══════════════════════════════════════════╝", Colors.RED))


def cmd_interactive(args):
    """Interactive wizard for building scenarios."""
    roe, _ = _enforce_roe_gate(args)

    industry_keys = list(INDUSTRIES.keys())
    industry_labels = [INDUSTRIES[k]["name"] for k in industry_keys]

    urgency_keys = list(URGENCY_TRIGGERS.keys())
    urgency_labels = [k.replace("_", " ").title() for k in urgency_keys]

    persona_keys = list(PERSONAS.keys())
    persona_labels = [PERSONAS[k]["name"] for k in persona_keys]

    scenario_labels = [s[1] for s in SCENARIO_TYPES]

    lang_keys = list(SUPPORTED_LANGUAGES)
    lang_labels = ["English", "Français", "Español", "Deutsch"]

    while True:
        _interactive_header()

        lang_idx = _menu_prompt("Select language", lang_labels)
        language = lang_keys[lang_idx]

        idx = _menu_prompt("Select scenario type", scenario_labels)
        key, label, gen_method, fmt_func = SCENARIO_TYPES[idx]

        if not roe.allows_vector(key):
            print(_c(f"\n  ⛔ '{key}' is not an allowed vector for this engagement.", Colors.RED))
            print(_c("     Allowed: " + ", ".join(roe.allowed_vectors), Colors.DIM))
            continue

        ind_idx = _menu_prompt("Select target industry", industry_labels)
        urg_idx = _menu_prompt("Select urgency level", urgency_labels)
        per_idx = _menu_prompt("Select attacker persona", persona_labels)
        company = _text_prompt("Target company name", "Target Corp")

        gen = RedtextGenerator(
            industry=industry_keys[ind_idx],
            urgency=urgency_keys[urg_idx],
            persona=persona_keys[per_idx],
            company_name=company,
            language=language,
        )

        kwargs = {}
        if key == "quishing":
            custom_url = _text_prompt("Phishing URL (leave blank for auto-generated)", "")
            if custom_url:
                kwargs["url"] = custom_url

        loading_animation(f"Generating {label}", 1.5)
        data = getattr(gen, gen_method)(**kwargs)
        print(fmt_func(data))

        while True:
            action = _menu_prompt("What next?", [
                "Export JSON", "Export Markdown", "Export HTML",
                "Generate Another", "Quit",
            ])
            if action == 0:
                path = _text_prompt("Filename", "scenario.json")
                path = export_json(data, path)
                print(_c(f"\n  Exported JSON: {path}", Colors.YELLOW))
            elif action == 1:
                path = _text_prompt("Filename", "scenario.md")
                path = export_markdown(data, path)
                print(_c(f"\n  Exported Markdown: {path}", Colors.YELLOW))
            elif action == 2:
                path = _text_prompt("Filename", "scenario.html")
                path = export_html(data, path)
                print(_c(f"\n  Exported HTML: {path}", Colors.YELLOW))
            elif action == 3:
                break
            elif action == 4:
                return


def cmd_list(args):
    """List available options."""
    loading_animation("Loading available options", 2.0)
    print(_c("\n  Available Industries:", Colors.BOLD + Colors.PURPLE))
    for key, val in INDUSTRIES.items():
        depts = ", ".join(val["departments"][:3])
        print(f"    {_c(key, Colors.YELLOW):30s} {val['name']} ({depts}...)")

    print(_c("\n  Available Personas:", Colors.BOLD + Colors.PURPLE))
    for key, val in PERSONAS.items():
        titles = ", ".join(val["titles"][:2])
        print(f"    {_c(key, Colors.YELLOW):30s} {val['name']} ({titles}...)")

    print(_c("\n  Urgency Levels:", Colors.BOLD + Colors.PURPLE))
    for key, val in URGENCY_TRIGGERS.items():
        print(f"    {_c(key, Colors.YELLOW):30s} e.g. \"{val[0]}\"")

    print(_c("\n  Psychological Principles:", Colors.BOLD + Colors.PURPLE))
    for key, val in PSYCH_PRINCIPLES.items():
        print(f"    {_c(key, Colors.YELLOW):30s} {val['description']}")
    print()


def cmd_generate(args):
    """Generate a redtext scenario."""
    roe, signer = _enforce_roe_gate(args, vector=args.command)

    gen = RedtextGenerator(
        industry=args.industry,
        urgency=args.urgency,
        persona=args.persona,
        company_name=args.company,
        language=args.language,
    )

    if args.seed is not None:
        random.seed(args.seed)

    messages = {
        "phishing": "Crafting phishing email",
        "smishing": "Crafting smishing message",
        "quishing": "Generating QR phishing scenario",
        "vishing": "Building vishing script",
        "physical": "Preparing physical pretext",
        "recon": "Planning reconnaissance",
        "c2": "Designing C2 channel",
        "full": "Assembling full attack scenario",
    }
    loading_animation(messages.get(args.command, "Generating"), 1.5)

    if args.command == "phishing":
        data = gen.generate_phishing_email(template_id=args.template)
        output = format_phishing_email(data)
    elif args.command == "smishing":
        data = gen.generate_smishing_message(template_id=args.template)
        output = format_smishing_message(data)
    elif args.command == "quishing":
        data = gen.generate_quishing_scenario(template_id=args.template, url=args.url)
        output = format_quishing_scenario(data)
    elif args.command == "vishing":
        data = gen.generate_vishing_script(script_id=args.template)
        output = format_vishing_script(data)
    elif args.command == "physical":
        data = gen.generate_physical_pretext(pretext_id=args.template)
        output = format_physical_pretext(data)
    elif args.command == "recon":
        data = gen.generate_recon_plan(template_id=args.template)
        output = format_recon_plan(data)
    elif args.command == "c2":
        data = gen.generate_c2_scenario(template_id=args.template)
        output = format_c2_scenario(data)
    elif args.command == "full":
        data = gen.generate_full_scenario()
        output = format_full_scenario(data)
    else:
        print(_c("  Unknown command. Use --help for usage.", Colors.RED))
        return

    print(output)

    _record_generation(args, roe, args.command, data, signer=signer)

    if args.export_json:
        path = export_json(data, args.export_json)
        print(_c(f"\n  ✓ Exported JSON: {path}", Colors.YELLOW))

    if args.export_md:
        path = export_markdown(data, args.export_md)
        print(_c(f"\n  ✓ Exported Markdown: {path}", Colors.YELLOW))

    if args.export_html:
        path = export_html(data, args.export_html)
        print(_c(f"\n  ✓ Exported HTML: {path}", Colors.YELLOW))

    if args.export_report:
        path = export_report(data, args.export_report)
        print(_c(f"\n  ✓ Exported Report: {path}", Colors.YELLOW))


# Attack mode → generator method + keyword arg carrying the template id.
_DEFENSE_MODES = {
    "phishing": ("generate_phishing_email", "template_id"),
    "smishing": ("generate_smishing_message", "template_id"),
    "quishing": ("generate_quishing_scenario", "template_id"),
    "vishing": ("generate_vishing_script", "script_id"),
    "physical": ("generate_physical_pretext", "pretext_id"),
    "recon": ("generate_recon_plan", "template_id"),
    "c2": ("generate_c2_scenario", "template_id"),
    "full": ("generate_full_scenario", None),
}


def cmd_defense(args):
    """Generate the blue-team defense playbook for an attack scenario."""
    gen = RedtextGenerator(
        industry=args.industry,
        urgency=args.urgency,
        persona=args.persona,
        company_name=args.company,
        language=args.language,
    )

    if args.seed is not None:
        random.seed(args.seed)

    method_name, id_kwarg = _DEFENSE_MODES[args.mode]
    kwargs = {}
    if id_kwarg and args.template:
        kwargs[id_kwarg] = args.template

    loading_animation(f"Building defense playbook ({args.mode})", 1.5)
    scenario = getattr(gen, method_name)(**kwargs)
    playbook = build_defense_playbook(scenario)

    print(format_defense_playbook(playbook))

    if args.export_json:
        path = export_json(playbook, args.export_json)
        print(_c(f"\n  ✓ Exported JSON: {path}", Colors.YELLOW))
    if args.export_md:
        path = export_markdown(playbook, args.export_md)
        print(_c(f"\n  ✓ Exported Markdown: {path}", Colors.YELLOW))
    if args.export_html:
        path = export_html(playbook, args.export_html)
        print(_c(f"\n  ✓ Exported HTML: {path}", Colors.YELLOW))


def cmd_gophish(args):
    """Dispatch GoPhish sub-subcommands."""
    subcmd = getattr(args, "gophish_command", None)
    if not subcmd:
        print(_c("  Use 'redtext-gen gophish --help' for available commands.", Colors.YELLOW))
        return

    if subcmd == "setup":
        _gophish_setup()
    elif subcmd == "templates":
        _gophish_templates(args)
    elif subcmd == "push":
        _gophish_push(args)
    elif subcmd == "campaign":
        _gophish_campaign(args)
    elif subcmd == "status":
        _gophish_status(args)


def _gophish_setup():
    """Interactive setup for GoPhish connection."""
    from .config import save_gophish_config

    print(_c("\n  GoPhish API Configuration\n", Colors.BOLD + Colors.CYAN))
    api_url = input("  GoPhish URL [https://localhost:3333]: ").strip() or "https://localhost:3333"
    api_key = input("  API Key: ").strip()
    verify_ssl_input = input("  Verify SSL? [Y/n]: ").strip().lower()
    verify_ssl = verify_ssl_input not in ("n", "no", "false", "0")

    if not api_key:
        print(_c("  Error: API key is required.", Colors.RED))
        return

    path = save_gophish_config(api_url, api_key, verify_ssl)
    print(_c(f"\n  Configuration saved to {path}", Colors.GREEN))


def _gophish_error(err):
    """Print a contextual error message for GoPhish failures."""
    from .gophish import GoPhishAPIError

    if isinstance(err, ValueError):
        print(_c(f"  Config error: {err}", Colors.RED))
        print(_c("    Run 'redtext-gen gophish setup' to configure.", Colors.DIM))
    elif isinstance(err, GoPhishAPIError):
        print(_c(f"  API error: {err}", Colors.RED))
        if err.status_code == 401:
            print(_c("    Check your API key — it may be invalid or expired.", Colors.DIM))
        elif err.status_code == 404:
            print(_c("    Resource not found — verify the name exists in GoPhish.", Colors.DIM))
        elif err.status_code and err.status_code >= 500:
            print(_c("    GoPhish server error — check the server logs.", Colors.DIM))
        elif "Connection error" in str(err) or "Connection refused" in str(err):
            print(_c("    Is GoPhish running? Check the URL and port.", Colors.DIM))
    else:
        print(_c(f"  Error: {err}", Colors.RED))


def _gophish_templates(args):
    """List templates from GoPhish server."""
    from .config import load_gophish_config
    from .gophish import GoPhishAPIError, GoPhishClient

    try:
        config = load_gophish_config(args)
        client = GoPhishClient(config["api_url"], config["api_key"], config["verify_ssl"])
        templates = client.get_templates()
    except (ValueError, GoPhishAPIError) as e:
        _gophish_error(e)
        return

    print(_c("\n  GoPhish Templates:\n", Colors.BOLD + Colors.CYAN))
    if not templates:
        print(_c("  No templates found.", Colors.DIM))
        return
    for t in templates:
        print(f"    {_c(str(t.get('id', '?')), Colors.YELLOW):>10s}  {t.get('name', 'Unnamed')}")
    print()


def _gophish_push(args):
    """Generate a phishing scenario and push it as a GoPhish template."""
    from .config import load_gophish_config
    from .gophish import GoPhishAPIError, GoPhishClient
    from .gophish_bridge import phishing_to_template

    _enforce_roe_gate(args, vector="phishing")

    gen = RedtextGenerator(
        industry=args.industry, urgency=args.urgency,
        persona=args.persona, company_name=args.company,
        language=getattr(args, "language", "en"),
    )

    if args.seed is not None:
        random.seed(args.seed)

    loading_animation("Crafting phishing template", 1.5)
    phishing_data = gen.generate_phishing_email(template_id=args.template)
    template_payload = phishing_to_template(phishing_data, template_name=args.name)

    print(format_phishing_email(phishing_data))
    print(_c(f"  Pushing as GoPhish template: {template_payload['name']}", Colors.YELLOW))

    try:
        config = load_gophish_config(args)
        client = GoPhishClient(config["api_url"], config["api_key"], config["verify_ssl"])
        result = client.create_template(
            name=template_payload["name"],
            subject=template_payload["subject"],
            text=template_payload["text"],
            html=template_payload["html"],
        )
    except (ValueError, GoPhishAPIError) as e:
        _gophish_error(e)
        return

    print(_c(f"\n  Template created (ID: {result.get('id', 'unknown')})", Colors.GREEN))


def _gophish_campaign(args):
    """Create a full GoPhish campaign."""
    from .config import load_gophish_config
    from .gophish import GoPhishAPIError, GoPhishClient
    from .gophish_bridge import build_campaign_config, parse_targets_csv

    try:
        config = load_gophish_config(args)
        client = GoPhishClient(config["api_url"], config["api_key"], config["verify_ssl"])

        if args.targets_csv:
            loading_animation("Parsing targets CSV", 0.5)
            try:
                targets = parse_targets_csv(args.targets_csv)
            except (ValueError, FileNotFoundError, PermissionError) as csv_err:
                print(_c(f"  CSV error: {csv_err}", Colors.RED))
                print(_c("    Expected columns: email, first_name, last_name, position", Colors.DIM))
                return
            client.create_group(args.group_name, targets)
            print(_c(f"  Created group '{args.group_name}' with {len(targets)} targets", Colors.GREEN))

        campaign_name = args.campaign_name or f"REDTEXT Campaign - {args.template_name}"
        campaign_config = build_campaign_config(
            scenario_name=campaign_name,
            template_name=args.template_name,
            group_name=args.group_name,
            smtp_name=args.smtp_name,
            landing_page=args.page_name,
            url=args.url,
            launch_date=args.launch_date,
        )

        loading_animation("Creating campaign", 1.0)
        result = client.create_campaign(**campaign_config)
    except (ValueError, GoPhishAPIError) as e:
        _gophish_error(e)
        return

    print(_c(f"\n  Campaign created (ID: {result.get('id', 'unknown')})", Colors.GREEN))
    if args.launch_date:
        print(_c(f"  Scheduled for: {args.launch_date}", Colors.YELLOW))
    else:
        print(_c("  Campaign launched immediately.", Colors.YELLOW))


def _gophish_status(args):
    """Display campaign results."""
    from .config import load_gophish_config
    from .gophish import GoPhishAPIError, GoPhishClient

    try:
        config = load_gophish_config(args)
        client = GoPhishClient(config["api_url"], config["api_key"], config["verify_ssl"])
        results = client.get_campaign_results(args.campaign_id)
    except (ValueError, GoPhishAPIError) as e:
        _gophish_error(e)
        return

    print(_c(f"\n  Campaign {args.campaign_id} Results:\n", Colors.BOLD + Colors.CYAN))
    stats = results.get("stats", {})
    if stats:
        for key, val in stats.items():
            label = key.replace("_", " ").title()
            print(f"    {_c(label + ':', Colors.GREEN)} {val}")
    else:
        for key, val in results.items():
            if isinstance(val, (str, int, float)):
                label = key.replace("_", " ").title()
                print(f"    {_c(label + ':', Colors.GREEN)} {val}")
    print()


def _ensure_utf8_output():
    """Force UTF-8 stdout/stderr so the banner and box-drawing characters do
    not crash on Windows consoles that default to a legacy code page (cp1252)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def main():
    _ensure_utf8_output()
    parser = argparse.ArgumentParser(
        prog="redtext-gen",
        description="Redtext — Social Engineering Scenario Builder for Red Teams",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Examples:\n"
               "  redtext-gen phishing --industry finance --urgency high\n"
               "  redtext-gen smishing --industry finance --urgency critical\n"
               "  redtext-gen quishing --industry tech --urgency high\n"
               "  redtext-gen vishing --persona vendor --company 'Acme Corp'\n"
               "  redtext-gen physical --industry healthcare\n"
               "  redtext-gen full --industry tech --urgency critical\n"
               "  redtext-gen list\n",
    )

    parser.add_argument("--no-banner", action="store_true", help="Suppress the banner")
    parser.add_argument("--no-disclaimer", action="store_true", help="Suppress the disclaimer")

    subparsers = parser.add_subparsers(dest="command", help="Generation mode")
    subparsers.add_parser("list", help="List available industries, personas, and options")

    verify_parser = subparsers.add_parser(
        "verify", help="Verify the integrity of a hash-chained evidence log")
    verify_parser.add_argument("evidence_log_path", metavar="LOG",
                               help="Path to the evidence log to verify")

    destroy_parser = subparsers.add_parser(
        "destroy",
        help="Destroy engagement data past its RoE retention policy")
    destroy_parser.add_argument("--roe", required=True, metavar="FILE",
                                help="RoE whose retention policy governs destruction")
    destroy_parser.add_argument("--manifest", required=True, metavar="FILE",
                                help="JSON list of data items: "
                                     "{'items':[{path,data_class,created}]}")
    destroy_parser.add_argument("--execute", action="store_true",
                                help="Actually delete (default: dry-run, delete nothing)")
    destroy_parser.add_argument("--evidence-log", default=None, metavar="FILE",
                                help="Append a tamper-evident 'destroy' entry here")
    destroy_parser.add_argument("--run-id", default=None, metavar="ID",
                                help="Correlation id for the destroy entry")

    def add_common_args(p):
        p.add_argument("-i", "--industry", default="tech", choices=list(INDUSTRIES.keys()),
                       help="Target industry (default: tech)")
        p.add_argument("-u", "--urgency", default="medium", choices=list(URGENCY_TRIGGERS.keys()),
                       help="Urgency level (default: medium)")
        p.add_argument("-p", "--persona", default="it_support", choices=list(PERSONAS.keys()),
                       help="Attacker persona (default: it_support)")
        p.add_argument("-c", "--company", default="Target Corp",
                       help="Target company name (default: Target Corp)")
        p.add_argument("-t", "--template", default=None,
                       help="Specific template ID to use")
        p.add_argument("-s", "--seed", type=int, default=None,
                       help="Random seed for reproducible output")
        p.add_argument("-l", "--language", default="en", choices=list(SUPPORTED_LANGUAGES),
                       help="Output language (default: en)")
        p.add_argument("--roe", default=None, metavar="FILE",
                       help="Path to a valid Rules of Engagement JSON (required to "
                            "generate; or set the REDTEXT_ROE environment variable)")
        p.add_argument("--evidence-log", default=None, metavar="FILE",
                       help="Append a tamper-evident 'generate' entry to this "
                            "hash-chained evidence log (or set REDTEXT_EVIDENCE_LOG)")
        p.add_argument("--run-id", default=None, metavar="ID",
                       help="Correlation id recorded in the evidence log "
                            "(auto-generated if omitted)")
        p.add_argument("--require-countersignature", action="store_true",
                       help="Require a valid client Ed25519 countersignature of "
                            "the RoE (<roe>.sig) before generating (needs [crypto])")
        p.add_argument("--trust-store", default=None, metavar="FILE",
                       help="Trust store of pinned client public keys for "
                            "--require-countersignature (or set REDTEXT_TRUST_STORE)")
        p.add_argument("--export-json", default=None, metavar="FILE",
                       help="Export scenario as JSON")
        p.add_argument("--export-md", default=None, metavar="FILE",
                       help="Export scenario as Markdown")
        p.add_argument("--export-html", default=None, metavar="FILE",
                       help="Export scenario as HTML report")
        p.add_argument("--export-report", default=None, metavar="FILE",
                       help="Export as structured red team findings report")

    for name, desc in [("phishing", "Generate phishing email"), ("smishing", "Generate smishing (SMS) message"),
                       ("vishing", "Generate vishing call script"),
                       ("physical", "Generate physical access pretext"),
                       ("recon", "Generate reconnaissance plan"),
                       ("c2", "Generate C2 channel plan"),
                       ("full", "Generate full attack scenario")]:
        add_common_args(subparsers.add_parser(name, help=desc))

    quishing_parser = subparsers.add_parser("quishing", help="Generate QR code phishing scenario")
    add_common_args(quishing_parser)
    quishing_parser.add_argument("--url", default=None, help="Custom phishing URL for QR code")

    interactive_parser = subparsers.add_parser("interactive", help="Interactive scenario builder wizard")
    interactive_parser.add_argument("--roe", default=None, metavar="FILE",
                                    help="Path to a valid Rules of Engagement JSON (required to "
                                         "generate; or set the REDTEXT_ROE environment variable)")

    # ── Blue-team defense playbook subcommand ──────────────────
    defense_parser = subparsers.add_parser(
        "defense",
        help="Generate a blue-team defense playbook for an attack vector",
    )
    add_common_args(defense_parser)
    defense_parser.add_argument(
        "--mode", default="full", choices=list(_DEFENSE_MODES.keys()),
        help="Attack vector to defend against (default: full)",
    )

    # ── ATT&CK phase subcommand ───────────────────────────────
    phase_parser = subparsers.add_parser(
        "phase",
        help="Generate scenario by MITRE ATT&CK phase",
        epilog="Phases: " + ", ".join(ATTACK_PHASES.keys()),
    )
    phase_parser.add_argument("attack_phase", choices=list(ATTACK_PHASES.keys()),
                              metavar="PHASE", help="ATT&CK phase name")
    add_common_args(phase_parser)

    # ── GoPhish integration subcommands ────────────────────────
    gophish_parser = subparsers.add_parser("gophish", help="GoPhish integration commands")
    gophish_sub = gophish_parser.add_subparsers(dest="gophish_command")

    gophish_sub.add_parser("setup", help="Configure GoPhish API connection")
    gophish_sub.add_parser("templates", help="List templates from GoPhish server")

    push_parser = gophish_sub.add_parser("push", help="Generate and push phishing template to GoPhish")
    add_common_args(push_parser)
    push_parser.add_argument("--name", default=None, help="Override template name in GoPhish")
    push_parser.add_argument("--gophish-url", default=None, help="GoPhish API URL")
    push_parser.add_argument("--gophish-key", default=None, help="GoPhish API key")
    push_parser.add_argument("--no-verify-ssl", action="store_true", help="Skip SSL certificate verification")

    camp_parser = gophish_sub.add_parser("campaign", help="Create a GoPhish campaign")
    camp_parser.add_argument("--template-name", required=True, help="GoPhish template name")
    camp_parser.add_argument("--group-name", required=True, help="GoPhish target group name")
    camp_parser.add_argument("--smtp-name", required=True, help="GoPhish SMTP profile name")
    camp_parser.add_argument("--page-name", required=True, help="GoPhish landing page name")
    camp_parser.add_argument("--url", required=True, help="Phishing URL")
    camp_parser.add_argument("--targets-csv", default=None, help="CSV file to auto-create target group")
    camp_parser.add_argument("--launch-date", default=None, help="Campaign launch date (ISO 8601)")
    camp_parser.add_argument("--campaign-name", default=None, help="Campaign name (auto-generated if omitted)")
    camp_parser.add_argument("--gophish-url", default=None, help="GoPhish API URL")
    camp_parser.add_argument("--gophish-key", default=None, help="GoPhish API key")
    camp_parser.add_argument("--no-verify-ssl", action="store_true", help="Skip SSL certificate verification")

    status_parser = gophish_sub.add_parser("status", help="Get campaign results")
    status_parser.add_argument("campaign_id", type=int, help="Campaign ID")
    status_parser.add_argument("--gophish-url", default=None, help="GoPhish API URL")
    status_parser.add_argument("--gophish-key", default=None, help="GoPhish API key")
    status_parser.add_argument("--no-verify-ssl", action="store_true", help="Skip SSL certificate verification")

    args = parser.parse_args()

    if not args.command:
        print(BANNER)
        parser.print_help()
        sys.exit(0)

    if not getattr(args, "no_banner", False):
        print(BANNER)

    if args.command == "list":
        cmd_list(args)
    elif args.command == "verify":
        cmd_verify(args)
    elif args.command == "destroy":
        cmd_destroy(args)
    elif args.command == "defense":
        if not getattr(args, "no_disclaimer", False):
            print(DISCLAIMER)
        cmd_defense(args)
    elif args.command == "gophish":
        cmd_gophish(args)
    elif args.command == "interactive":
        try:
            cmd_interactive(args)
        except KeyboardInterrupt:
            print(_c("\n\n  Session ended.\n", Colors.DIM))
    elif args.command == "phase":
        if not getattr(args, "no_disclaimer", False):
            print(DISCLAIMER)
        # Map ATT&CK phase to scenario type and generate
        mapped_type = get_phase_scenario_type(args.attack_phase)
        phase_label = ATTACK_PHASES[args.attack_phase]
        print(_c(f"  ATT&CK Phase: {phase_label} → generating {mapped_type} scenario\n", Colors.MAGENTA))
        args.command = mapped_type
        cmd_generate(args)
    else:
        if not getattr(args, "no_disclaimer", False):
            print(DISCLAIMER)
        cmd_generate(args)


if __name__ == "__main__":
    main()
