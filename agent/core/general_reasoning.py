"""Explain failures by what the evidence means, for incidents no specific rule recognises.

Three questions, none of which depends on a known error wording:
1. Did an error end the run, and does the run record confirm it? Then classify the reported operation.
2. Did the run succeed but miss its destination? Then compare deployed settings with what the run used.
3. Is the output itself wrong? Output that disagrees with its input points at the transform. Output that
   reconciles with a measurably abnormal input points at the data.

Text that does not say what went wrong stays unexplained.
"""
import csv
from dataclasses import dataclass, replace
from datetime import timedelta
import re
from statistics import median

from agent.core.diagnostic_evidence import (
    Cause, active_pipeline, citation, entry, event_time, json_fields, latest_run, lines, missing_publication, payload,
    recent_log, recovered, run_evidence, time_of, totals, totals_match,
)
from agent.core.layout import UNKNOWN, phase

CLEAR = 3        # evidence a class needs before it can be named
MARGIN = 2       # and how far ahead of the next class it must be
OVERRULE = 4     # evidence needed to overrule a wording rule that rests on the same single line
NON_PRODUCTION = r"(?:^|[-_./])(?:dev|test|staging|sandbox|shadow|scratch|tmp|qa|uat|archive|legacy|backup)(?:[-_./]|$)"
HARM = r"\b(?:capped|wiped|deleted|removed|discarded|dropped|skipped|truncated|overwr\w+|ignored|excluded|(?:prior|wrong|previous|next) day)\b"

# (class, weight, meaning). Text is matched after CamelCase and snake_case names are split into words.
CONCEPTS = tuple((domain, weight, re.compile(pattern, re.I)) for domain, weight, pattern in (
    # The delivery or the execution did not complete.
    ("data_pipeline", 4, r"\b(?:checksum|sha ?256|md5(?: ?sum)?|digest|crc)\b.*\b(?:mismatch|match|differ\w*|invalid|not agree)\b"),
    ("data_pipeline", 4, r"\b(?:incomplete|partial|truncated|interrupted|aborted|corrupt\w*)\b.*\b(?:upload|download|read|transfer|file|archive|stream|part|delivery|object)\b"),
    ("data_pipeline", 4, r"\bmultipart\b|\bmissing part\b|\bunexpected end of (?:file|stream|data)\b|\bmid.?transfer\b"),
    ("data_pipeline", 3, r"\bbytes?\b.*\bexpected\b|\bexpected\b.*\bbytes\b|\bnot a (?:zip|gzip\w*|tar) file\b"),
    ("data_pipeline", 4, r"\bpaginat\w+|\bpage tokens?\b|\bcursor\b.*\brepeat|\brepeat\w*\b.*\b(?:cursor|token|page)\b"),
    ("data_pipeline", 4, r"\b(?:offset|watermark|checkpoint|retention|partition)\b.*\b(?:out of range|below|behind|earlier|earliest|overlap\w*|missing|expired|stale)\b"),
    ("data_pipeline", 4, r"\b(?:marker|manifest|file|object|delivery|feed|source|partition)\b.*\b(?:absent|not found|missing|not ready|never arrived|not arrive\w*|late|empty)\b"),
    ("data_pipeline", 4, r"\boom ?killed\b|\bsigkill\b|\bsigterm\b|\bout of memory\b|\bexit(?:ed)? (?:code )?137\b|\b(?:worker|executor|container|process|pod)\b.*\b(?:lost|killed|terminated|evicted|died|exited)\b"),
    ("data_pipeline", 6, r"\b(?:is |has |of |contained? )0 (?:bytes|rows|records)\b|\bempty (?:file|data|feed|input|delivery)\b|\bno (?:rows|records|data) (?:in|to parse|delivered)\b"),
    ("data_pipeline", 4, r"\bdisk ?full\b|\bno space left\b|\bdisk quota\b|\benospc\b"),
    ("data_pipeline", 4, r"\bdeadlock\b|\block (?:timeout|not available|wait)\b|\bwaiting for\b.*\block\b|\bserialization failure\b|\bconcurrent (?:backfill|run|update|write)"),
    ("data_pipeline", 4, r"\b(?:blob|file|object|key|path)\b.*\bdoes not exist\b|\b(?:transfer|download|copy|sync|upload)\b.*\b(?:stopped|cut off|halted|stalled)\b|\bsize\b.*\bmanifest\b|\bmanifest\b.*\bsize\b"),
    ("data_pipeline", 4, r"\b(?:job|process|task|worker)\b.*\bterminated by\b|\bkilled\b.*\b(?:kernel|memory|gib|mib)\b"),
    ("data_pipeline", 3, r"\btask\b.*\b(?:timeout|timed out|time ?out|exceeded)\b|\bexecution timeout\b"),
    ("data_pipeline", 7, r"\bmid.?(?:stream|transfer|download|upload|file)\b"),  # The connection worked, then the delivery was cut.
    ("data_pipeline", 4, r"\bmagic (?:bytes?|numbers?)\b|\bdecompress\w*|\btruncated write\b|\bstored block\b"),
    ("data_pipeline", 4, r"\bbroken ?pipe\b|\bstale (?:file )?handle\b|\bnfs\b|\bmount(?: point)?\b.*\b(?:stale|lost|missing|unavailable|dropped)\b"),
    ("data_pipeline", 5, r"\b(?:replication|replica|wal|binlog|cdc|change data capture)\b.*\b(?:slot|lag|sender|dropped|behind|lost|position)\b"),
    ("data_pipeline", 4, r"\blist(?:ing|ed)?\b.*\b(?:truncated|continuation|incomplete)\b"),
    ("data_pipeline", 5, r"\b(?:watermark|checkpoint|cursor|high.?water mark)\b.*\b(?:compared|skip\w*|units?|milliseconds|ahead|future|mismatch\w*|reset)\b"),
    ("data_pipeline", 5, r"\bconsumer group\b|\brebalanc\w+|\bpoll interval\b|\boffset commit\b|\bcommit\w* offsets?\b"),
    ("data_pipeline", 4, r"\b(?:stale|orphan\w*|advisory|leftover|existing)\b.*\block(?: ?file)?\b|\block(?: ?file)?\b.*\b(?:held|stale|already exists|dead)\b"),
    ("data_pipeline", 5, r"\binodes?\b|\berrno 28\b|\btemp(?:orary)? (?:file|space|disk)\b.*\b(?:limit|exceeded|full|exhausted)\b|\bspill\w*\b.*\bdisk\b"),
    ("data_pipeline", 4, r"\b(?:archive|stream|file|payload|object)\b.*\bdamaged\b|\bend of archive\b|\bno such (?:file|object|key)\b"),
    ("data_pipeline", 4, r"\b(?:network share|input/output error|i/o error)\b|\b(?:shard|iterator|stream position)\b.*\b(?:expired|lost|closed)\b"),
    # The delivered structure breaks the declared contract.
    ("schema_contract", 4, r"\bschema\b|\bcontract\b"),
    ("schema_contract", 4, r"\bexpect(?:ed|s)? (?:\d+ |an? |the )?(?:columns?|fields?)\b|\b(?:columns?|fields?|row length)\b.*\b(?:expected|expects|got|saw)\b"),
    ("schema_contract", 4, r"\binvalid (?:input )?(?:syntax|value|literal) for (?:type|column|field|int\w*)\b|\bdoes not match (?:the )?(?:format|type|pattern)\b|\bnot (?:an example of|a valid) \w+|\btoo long for type\b|\bvalue too long\b"),
    ("schema_contract", 3, r"\benum\b|\bunexpected value\b.*\bcolumn\b|\ballowed values\b|\bdata ?type\b|\btype mismatch\b"),
    ("schema_contract", 3, r"\b(?:tokeniz\w+|unterminated|unquoted|unescaped|embedded newline|delimiter|malformed (?:row|record|line|json))\b|\b(?:json|avro|protobuf|parquet|xml|csv)\b.*\b(?:decode|parse|type|format|exception|error)\b"),
    ("schema_contract", 3, r"\bunicode\b|\bcodec\b|\bcan'?t decode\b|\bencoding\b|\bnot ?null\b.*\b(?:constraint|violat\w*)\b|\bunknown field\b|\bcolumn\b.*\b(?:renamed|removed|reordered|missing|dropped)\b"),
    ("schema_contract", 4, r"\b(?:record|row|line)\b.*\bhas \d+ (?:fields?|columns?)\b|\bmust be (?:numeric|a number|an? (?:integer|date|string|boolean|timestamp))\b|\b(?:dates?|format|type)\b.*\b(?:switched|changed) (?:from|to)\b|\b(?:switched|changed) from\b.*\b(?:dates?|format|type)\b"),
    ("schema_contract", 3, r"\b(?:mandatory|required)\b.*\b(?:absent|missing|not present)\b|\b(?:could not|cannot|failed to) (?:convert|cast|coerce)\b|\bnumeric (?:field )?overflow\b|\bprecision\b.*\bscale\b"),
    ("schema_contract", 4, r"\b(?:varchar|char|text)\b.*\bcharacters?\b|\barrived as\b|\b(?:leading|trailing) (?:space|whitespace|comma)\b|\bheader mismatch\b"),
    ("schema_contract", 7, r"\boverflow\w*\b.*\b(?:numeric|decimal|integer|bigint|smallint|varchar)\b"),  # A declared type is too small.
    # A managed cloud service limited or interrupted the operation.
    ("gcp_service", 4, r"\b(?:big ?query|dataflow|dataproc|pub ?/?sub|spanner|cloud (?:storage|sql|functions?|run|composer)|secret manager|bigtable|vertex)\b|\bmemory ?store\b|\bgoogle cloud\b"),
    ("gcp_service", 4, r"\bgoogle(?:\.| )api\b|\bgoogleapi\w*|\bzone resource pool\b|\bresource ?exhausted\b"),
    ("gcp_service", 2, r"\bquota\b|\brate limits?\b|\bslots?\b|\bregional\b|\bbackend error\b|\bservice (?:is )?(?:currently )?unavailable\b"),
    # Identity, permission or the network path was refused.
    ("auth_connectivity", 5, r"\b(?:password|authenticat\w+|unauthori[sz]ed|credentials?|kerberos|scram|pg hba|invalid grant|login|log in|nologin)\b"),
    ("auth_connectivity", 5, r"\b(?:permission|access|privileges?)\b.*\bdenied\b|\baccess denied\b|\bpermission denied\b|\bforbidden\b|\bdoes not have\b.*\b(?:access|permission|\w+\.\w+\.\w+)\b|\brole\b.*\b(?:does not exist|not permitted|disabled|revoked)\b"),
    ("auth_connectivity", 5, r"\b(?:ssl|tls|x509|certificate|cert|host key|public ?key|private key|passphrase)\b"),
    ("auth_connectivity", 5, r"\bconnection (?:refused|timed out)\b|\bno route to host\b|\bfirewall\b|\begress\b|\bnetwork (?:is )?unreachable\b|\bname resolution\b|\bcould not translate host\b|\bnxdomain\b|\bdns\b|\bname or service not known\b|\bgetaddrinfo\b|\bgaierror\b"),
    ("auth_connectivity", 5, r"\bephemeral ports?\b|\bport exhaustion\b|\bconnection reset\b|\b(?:tcp|network|socket) handshake\b|\bpeering\b|\bsecurity group\b|\b(?:inbound|outbound|ingress) rule\b|\bprivate (?:service connect|link|endpoint)\b"),
    ("auth_connectivity", 3, r"\b(?:token|secret|key|account|user)\b.*\b(?:expired|revoked|rotated|disabled|locked|suspended|deactivated)\b"),
    # An external dependency answered badly or not at all.
    ("api_dependency", 4, r"\bhttps?\b.*\b[45]\d\d\b|\b[45]\d\d\b.*\b(?:error|response|status|unavailable|gateway|requests?|gone|endpoint|from)\b|\btoo many requests\b|\bretry.after\b"),
    ("api_dependency", 4, r"\bexternal api\b|\b(?:response|payload|endpoint|vendor|provider|upstream api|graph ?ql|circuit breaker)\b"),
    ("api_dependency", 3, r"\bread timed out\b|\bread timeout\b|\brequests exceptions?\b"),
    # Our own code raised a programming error.
    ("app_code", 3, r"\b(?:attribute|name|type|key|index|import|module not found|unbound local|recursion|zero division|assertion|not implemented|value|syntax|indentation) error\b"),
    ("app_code", 4, r"(?<![\w/])(?:repo/)?[\w/.-]+\.(?:py|rb|js|ts|java|scala|go):\d+\b"),
    # The query itself is wrong.
    ("sql_transform", 5, r"\bundefined (?:column|table|function)\b|\bgrouping error\b|\bgroup by clause\b|\bsyntax error at or near\b|\bcardinality violation\b|\bsub ?query\b|\baggregate function\b|\bambiguous column\b|\bcolumn\b.*\bdoes not exist\b|\b(?:sqlstate|psycopg\w*|sql)\b.*\bdivision by zero\b"),
    # A deployed setting is the subject of the message.
    ("infra_config", 5, r"\bconfigured\b|\bconfig(?:uration)? (?:error|key|value)\b|\benvironment variable\b|\benv(?:ironment)? var\b|\bmisconfigur\w+|\bsettings?\b.*\b(?:invalid|unknown|unsupported|must)\b"),
    # The values are present and well formed, but wrong.
    ("data_quality", 4, r"\bquality\b|\bexpectation\b|\b(?:values?|amounts?|rows?)\b.*\bout of (?:range|bounds)\b|\boutliers?\b|\banomal\w+|\bnegative (?:values?|amounts?)\b|\bduplicate (?:key|id|row|value|record)s?\b|\buniqueness\b|\b\d+% of rows\b|\bthreshold\b.*\brows?\b|\bnull\b.*\b(?:values|rate|ratio)\b"),
))
# Where a failure happened is weak evidence: it breaks ties and never names a class alone.
STAGE_HINT = {
    "extract": {"data_pipeline": 1}, "validate": {"schema_contract": 1, "data_quality": 1}, "enrich": {"api_dependency": 1},
    "load": {}, "summarize": {"sql_transform": 1},
}
# Combinations a stage cannot produce.
IMPOSSIBLE = {
    "extract": {"sql_transform"}, "validate": {"gcp_service"}, "enrich": {"sql_transform"},
}


def deployed_settings(result):
    """Every scalar in the deployed configuration as (path, key, value, exact line). Repeated key names stay separate."""
    found, parents = [], []
    for line in lines(result):
        match = re.match(r"^(\s*)([\w.-]+)\s*:\s*(.*?)\s*$", line)
        if not match or line.lstrip().startswith("#"):
            continue
        depth, key, value = len(match[1]), match[2], re.sub(r"\s+#.*$", "", match[3])
        parents = [item for item in parents if item[0] < depth]
        if value:
            text = value.strip("\"'").replace("\\\\", "\\") if value[0] == '"' else value.strip("'")
            found.append((".".join([*(name for _, name in parents), key]), key, text, line.strip()))
        else:
            parents.append((depth, key))
    return found


UNTELLING = frozenset("""error errors exception failed failure fatal unknown unexpected condition operation step task code status
    exit internal worker output stopped aborted abort process runtime contact support reference details message check complete
    completed incomplete finish with from this that while during after before have been were native module""".split())


@dataclass(frozen=True)
class Reading:
    domain: str | None
    scores: dict


def _words(text):
    """Split exception and field names into words, keeping the original text for exact names."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    return f"{text}\n{re.sub(r'[_]+', ' ', spaced)}"


def read_failure(step, message, layout) -> Reading:
    """Score each class from the reported operation, the named component and the stage."""
    text, stage = _words(message), phase(step)
    scores = {}
    for domain, weight, pattern in CONCEPTS:
        if domain not in IMPOSSIBLE.get(stage, ()) and pattern.search(text):
            scores[domain] = max(scores.get(domain, 0), weight)
    # Naming a component says which dependency the step was using.
    named = {role for role in ("api", "database", "source") if getattr(layout, role) != UNKNOWN
             and re.search(rf"(?<!\w){re.escape(getattr(layout, role))}(?!\w)", message, re.I)}
    remote = "api" in named or stage == "enrich" and bool(re.search(r"https?://|\bhost=", message))
    if stage == "enrich" and not remote and layout.database not in message:
        remote = bool(re.search(r"\b(?:by|from|to|at) [\w-]+(?:\.[\w-]+)+\b", message))  # A named outside host.
    if remote:
        scores["api_dependency"] = scores.get("api_dependency", 0) + 3
        if re.search(r"\b(?:certificate|cert|handshake|connection (?:reset|closed))\b|\bclosed the connection\b", text, re.I):
            scores.pop("auth_connectivity", None)  # The remote side presents this certificate, not our login.
    elif stage != "enrich" and "api_dependency" in scores:
        scores["api_dependency"] -= 2  # Storage and database clients also speak of responses and payloads.
    if not scores:
        return Reading(None, {})
    if stage == "enrich" and "api_dependency" in scores:
        # The remote side of a call owns its own certificate, payload and limits.
        for domain in ("schema_contract", "gcp_service", "data_pipeline"):
            scores.pop(domain, None)
    raised = re.search(r"\b\w+(?:Error|Exception):.*\.(?:py|rb|js|ts|java|scala|go):\d+\b", message)
    from_sql = re.search(r"\b(?:psycopg\w*|sqlstate|sql|query|undefined ?(?:column|table|function)|database ?error)\b", text, re.I)
    if raised and not from_sql:
        scores.pop("sql_transform", None)  # Our own handler raised this, whatever words it used.
    elif scores.get("sql_transform") and not from_sql and re.search(r"\bcolumn\b.*\bdoes not exist\b", text, re.I):
        scores["sql_transform"] = 1  # Nothing says whether a query or a file lacked the column.
    if "app_code" in scores and not re.search(r"\.(?:py|rb|js|ts|java|scala|go):\d+\b", message):
        scores["app_code"] -= 1  # The exception type alone does not show the fault is in this repository.
    if "database" in named and re.search(r"\b(?:disk|volume|storage|space|memory|connections?)\b.*\b(?:full|left|exhausted|exceeded)\b", text, re.I):
        scores["gcp_service"] = scores.pop("data_pipeline", 0) + 2  # The managed database ran out, not the job.
    if "schema_contract" in scores and "data_quality" not in scores:
        # Validation judges the contract. A parse failure in another step may just as well be corrupt content.
        scores["schema_contract"] += 1 if stage == "validate" else -1
    if stage == "summarize" and re.search(r"\b(?:psycopg\w*|sqlstate|sql|query)\b", text, re.I):
        scores["sql_transform"] = max(scores.get("sql_transform", 0), CLEAR)  # The database rejected the summary query.
    for domain, weight in STAGE_HINT.get(stage, {}).items():
        if domain in scores:
            scores[domain] += weight
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    lead = ranked[0][1] - (ranked[1][1] if len(ranked) > 1 else 0)
    clear = ranked[0][1] >= CLEAR and lead >= (MARGIN if len(ranked) > 1 else 0)
    return Reading(ranked[0][0] if clear else None, dict(ranked))


def _component(layout, domain, step):
    stage = phase(step)
    if domain == "data_pipeline" or domain == "auth_connectivity" and stage == "extract":
        return layout.source if stage in {"extract", "validate"} else layout.step
    chosen = {"schema_contract": layout.source, "sql_transform": layout.summary, "auth_connectivity": layout.database,
              "api_dependency": layout.api, "data_quality": layout.raw}.get(domain, layout.step)
    return chosen if chosen != UNKNOWN else layout.step


def terminal_failure(reads, alert, run):
    """The error that ended this run: named in the log and repeated in the run's own record."""
    if run.get("status") not in {"failed", "partial", "skipped"} or reads.layout.ambiguous_scope:
        return None
    recorded = " ".join(str(run.get("error") or "").split()).casefold()
    started, finished, stamp = time_of(run.get("started_at")), time_of(run.get("finished_at")), time_of(alert["time"])
    # The log's own closing line also marks the end of the run. An error after both belongs to another event.
    closing = [event_time(row) for row in active_pipeline(reads, alert) if (parsed := entry(row)) and parsed[1] == "run"
               and re.search(r"\brun (?:failed|complete)", row)]
    if finished and stamp:
        stamp = min(stamp, max([finished, *filter(None, closing)]) + timedelta(seconds=2))
    if not recorded or not started or not stamp:
        return None
    for row in active_pipeline(reads, alert):
        parsed, when = entry(row), event_time(row)
        if not parsed or parsed[0] != "ERROR" or parsed[1] == "run" or not when or not started <= when <= stamp:
            continue
        said = " ".join(parsed[2].split()).casefold()
        if (said in recorded or recorded in said) and not recovered(reads, alert, row, parsed[1]):
            return row, parsed[1], parsed[2], when
    return None


def _config_changes(reads, run):
    """Setting changes recorded before this run."""
    records = payload(reads.get("changes"))
    started = time_of(run.get("started_at"))
    return [item for item in records if isinstance(item, dict) and str(item.get("type", "")).startswith("config")
            and started and (when := time_of(item.get("time"))) and when <= started] if isinstance(records, list) else []


def _named_setting(reads, run, message):
    """A deployed setting whose exact value the failing step reports as the thing it could not work with."""
    changes = " ".join(str(item.get("description", "")) for item in _config_changes(reads, run))
    for path, key, value, row in deployed_settings(reads.get("config")):
        found = re.search(rf"(?<!\w){re.escape(key)}\s*[=:]\s*['\"]?{re.escape(str(value))}(?=['\"\s,;)\]]|$)", message, re.I)
        blamed = found and re.search(r"\b(?:configured|setting|config(?:uration)?)\b[^=]{0,60}$", message[:found.start()], re.I)
        if found and (blamed or re.search(rf"(?<!\w){re.escape(key)}(?!\w)", changes)):
            return path, value, row
    return None


def _failed_run(reads, alert, run, reviews):
    found = terminal_failure(reads, alert, run)
    if not found:
        return None
    row, step, message, when = found
    names, run_ref = reads.layout, run_evidence(reads, run)
    if not run_ref:
        return None
    refs = [citation(reads["pipeline"], row, "The failing step recorded this error."),
            {**run_ref, "why_it_supports": "The run's own record ends with the same error and a failed status."}]
    statement = f"The {step} step ended the run: {message.rstrip('.')}."
    if setting := _named_setting(reads, run, message):
        key, value, quote = setting
        return Cause("infra_config", names.step, f"{statement} {names.config} deploys {key}={value}, the value the step rejected.",
                     [refs[0], citation(reads["config"], quote, "The deployed configuration holds the reported value."), refs[1]],
                     when, mechanism=f"setting:{key}")
    reading = read_failure(step, message, names)
    domain, note, origin = reading.domain, "", "terminal"
    if domain == "infra_config" and not re.search(r"environment variable|\benv\b", _words(message), re.I):
        return None  # The message blames a setting that the deployed configuration does not confirm.
    change = _blamed_change(reads, message)
    if change and domain not in {"sql_transform", "infra_config"}:
        domain = "app_code"  # The error points into a file that was edited just before it started failing.
    if domain is None:
        domain = _reviewed_class(reviews, reads, row, message, phase(step))
        if domain is None:
            return None
        note, origin = " The model review suggested this class for the verified error.", "reviewed"
    if domain == "app_code":
        if change:
            refs.append(citation(*change, "A change before this run edited the failing file."))
            statement += f" A change before this run edited that file: {change[1].lstrip('+').strip()}."
    return Cause(domain, _component(names, domain, step), statement + note, refs, when, mechanism=f"{origin}:{phase(step)}")


def _reviewed_class(reviews, reads, row, message, stage):
    """Let the model name the class of an error that is already verified, never invent the error.

    It must cite the terminal error itself and report no contradiction. Reviews that disagree cancel out, and an
    error that says nothing specific stays unexplained whatever the model proposes.
    """
    telling = {word for word in re.findall(r"[a-z]{4,}", _words(message).lower())} - UNTELLING
    if len(telling) < 3:
        return None
    call = reads["pipeline"]["call_id"]
    chosen = set()
    for items, packet in reviews:
        cited = {item["id"] for item in packet["excerpts"] if item["call_id"] == call and row in item["quote"]}
        chosen |= {item["domain"] for item in items if cited & set(item["supports"]) and not item["contradicts"]
                   and item["domain"] != "infra_config" and item["domain"] not in IMPOSSIBLE.get(stage, ())}
    if len(chosen) != 1:
        return None
    return chosen.pop()


def _blamed_change(reads, message):
    """An added line in the file that the exception names."""
    path = re.search(r"([\w./-]+\.(?:py|rb|js|ts|java|scala|go)):\d+\b", message)
    if not path:
        return None
    wanted = path[1].removeprefix("repo/")
    for slot, diff in reads.items():
        if not slot.startswith("diff-"):
            continue
        current = ""
        for line in lines(diff):
            if line.startswith("+++ "):
                current = line[4:].removeprefix("b/").strip()
            elif current == wanted and line.startswith("+") and line[1:].strip():
                return diff, line
    return None


def _harmful_setting(reads, alert, run):
    """The run succeeded, but it says that a deployed setting made it lose or misplace rows."""
    if run.get("status") != "success" or reads.layout.ambiguous_scope:
        return None
    changes = " ".join(str(item.get("description", "")) for item in _config_changes(reads, run))
    lost = type(run.get("rows_in")) is int and type(run.get("rows_out")) is int and run["rows_out"] < run["rows_in"]
    for row in active_pipeline(reads, alert):
        parsed = entry(row)
        if not parsed or not (re.search(HARM, parsed[2], re.I) or lost and parsed[0] == "WARN"):
            continue
        for path, key, value, quote in deployed_settings(reads.get("config")):
            exact = rf"(?<!\w){re.escape(key)}\s*[=:]\s*['\"]?{re.escape(value)}(?=['\"\s,;)\]]|$)"
            if not re.search(exact, parsed[2], re.I):
                continue
            changed = re.search(rf"(?<!\w){re.escape(key)}(?!\w)", changes) and re.search(rf"(?<!\w){re.escape(value)}(?!\w)", changes)
            if not changed and reads.layout.config not in parsed[2] and not re.search(r"\bconfig(?:ured|uration)?\b", parsed[2], re.I):
                continue
            refs = [citation(reads["config"], quote, "The deployed configuration holds this value."),
                    citation(reads["pipeline"], row, "The run reports what the setting did.")]
            if run_ref := run_evidence(reads, run):
                refs.append(run_ref)
            recent = " It was changed shortly before this run." if changed else ""
            return Cause("infra_config", reads.layout.step,
                         f"{reads.layout.config} deploys {path}={value}.{recent} The run reported success, but its log shows the effect: "
                         f"{parsed[2].rstrip('.')}.", refs, event_time(row), mechanism=f"setting:{path}")
    return None


def _wrong_destination(reads, alert, run):
    """The run succeeded, its output is missing where readers look, and it used a non-production setting."""
    dashboard = recent_log(reads, "dashboard", alert)
    if run.get("status") != "success" or not run.get("rows_out") or not dashboard or not missing_publication(dashboard[-1], run):
        return None
    changes = " ".join(str(item.get("description", "")) for item in _config_changes(reads, run))
    for key, _, value, quote in deployed_settings(reads.get("config")):
        if len(value) < 4:
            continue
        exact = rf"(?<![\w-]){re.escape(value)}(?![\w-])"
        if not (re.search(NON_PRODUCTION, value, re.I) or re.search(exact, changes)):
            continue
        used = next((row for row in active_pipeline(reads, alert) if (parsed := entry(row)) and parsed[0] == "INFO"
                     and phase(parsed[1]) == "load" and re.search(exact, parsed[2])), None)
        if used:
            return Cause("infra_config", reads.layout.step,
                         f"{reads.layout.config} deploys {key}={value}. The load used it and reported success, so the output went "
                         f"to {value} and the published partition is missing.",
                         [citation(reads["config"], quote, "The deployed configuration selects this destination."),
                          citation(reads["pipeline"], used, "The load used that destination."),
                          citation(reads["dashboard"], dashboard[-1], "The expected output is missing where it is read.")],
                         event_time(used), mechanism=f"destination:{key}")
    return None


_SQL = r"\b(?:SELECT|FROM|WHERE|JOIN|GROUP BY|HAVING|OVER|PARTITION BY|ORDER BY|CASE|SUM|COUNT|AVG|MIN|MAX|DISTINCT|UNION|EXTRACT|DATE_TRUNC|COALESCE|INTERVAL)\b"


def describe_change(diff):
    """The file, commit and full before and after text of a query change."""
    added, removed = _changed_query(diff)
    path = next((line[4:].removeprefix("b/").strip() for line in lines(diff) if line.startswith("+++ ")), "the query")
    commit = str((diff.get("args") or {}).get("commit", ""))[:7]
    new, old = (" ".join(line[1:].strip().strip('"').strip() for line in part) for part in (added, removed))
    return f"{path}{f' (commit {commit})' if commit else ''}", old, new


def _changed_query(diff):
    """The added and removed SQL of a change, ignoring lines that only moved."""
    changed = [line for line in lines(diff) if re.match(r"[+-](?![+-]{2})", line)]
    text = {sign: [" ".join(line[1:].split()) for line in changed if line[0] == sign] for sign in "+-"}
    added = [line for line in changed if line[0] == "+" and " ".join(line[1:].split()) not in text["-"] and re.search(_SQL, line)]
    removed = [line for line in changed if line[0] == "-" and " ".join(line[1:].split()) not in text["+"] and re.search(_SQL, line)]
    return added, removed


def _wrong_transform(reads, alert, run):
    """The summary disagrees with the rows it was built from, and one change before the run edited that query."""
    values = totals(reads)
    if values and run.get("rows_out") == 0 and values.get("summary_count") is None and values.get("summary_total") is None:
        values = {**values, "summary_count": 0, "summary_total": 0}  # The query returned nothing for this day.
    if (run.get("status") != "success" or not values or totals_match(values) or values.get("day") != run.get("summary_day")
            or any(not isinstance(values.get(key), (int, float)) for key in ("raw_count", "summary_count", "raw_total", "summary_total"))):
        return None
    if values["raw_count"] != run.get("rows_in"):
        return None  # The input itself is incomplete, so the query is not the first suspect.
    found = [(diff, added, removed) for slot, diff in reads.items() if slot.startswith("diff-")
             for added, removed in [_changed_query(diff)] if added and removed]
    written = next((row for row in reversed(active_pipeline(reads, alert)) if (parsed := entry(row))
                    and phase(parsed[1]) == "summarize" and reads.layout.summary in parsed[2]), None)
    quote = json_fields(reads["totals"], ("raw_total", "summary_total", "raw_count", "summary_count"))
    if len(found) != 1 or not written or not quote:
        return None
    diff, added, removed = found[0]
    path, old, new = describe_change(diff)
    return Cause("sql_transform", reads.layout.summary,
                 f"A change to {path} altered the summary query. The summary holds {values['summary_count']} records totalling "
                 f"{values['summary_total']}, but the loaded input holds {values['raw_count']} records totalling {values['raw_total']}. "
                 f"The query changed from: {old} to: {new}",
                 [citation(diff, added[0], "This change edited the query before the run."),
                  citation(reads["totals"], quote, "Recomputing the total from the loaded rows gives a different result."),
                  citation(reads["pipeline"], written, "The run wrote this summary.")],
                 event_time(written), mechanism="transform:query-change")


def _history(reads, run, field):
    """Earlier runs' values from the run metrics."""
    rows = lines(reads.get("metrics"))
    table = list(csv.DictReader(rows[1:])) if len(rows) > 2 else []
    found = []
    for item in table:
        try:
            if item.get("run_id") != run.get("run_id"):
                found.append(float(item[field]))
        except (KeyError, TypeError, ValueError):
            continue
    return found


def _reported_ratio(message):
    """How far a check says the output moved from a value it also states."""
    now = re.search(r"\b\w*(?:total|sum|count|value)\w*\s*=\s*(\d+(?:\.\d+)?)", message, re.I)
    before = re.search(r"\b(?:prior|previous|baseline|yesterday|earlier|expected)\b[^=]{0,30}=\s*(\d+(?:\.\d+)?)", message, re.I)
    if not now or not before or not float(before[1]):
        return None
    return float(now[1]), float(now[1]) / float(before[1])


def _measured_defect(step, message, run):
    """How many rows the run's own data check says are wrong. None when it passed or names no count."""
    named = re.search(r"(?:^|_)(?:quality|check|expectation|validator)(?:_|$)", step, re.I) or re.search(
        r"\b(?:quality|expectation|check)\b", message, re.I)
    if not named or re.search(r"\b(?:passed|within|tolera\w+|allowed|acceptable|as expected|informational|below (?:the )?threshold)\b", message, re.I):
        return None
    found = re.search(r"\b(\d+)\s*(?:/|of|out of)\s*(\d+)\b[^;]{0,20}?\b(?:rows?|records?|values?)\b|\b(\d+)\s+(?:rows?|records?)\b", message, re.I)
    total = run.get("rows_out")
    if not found or type(total) is not int or not total:
        return None
    bad, checked = int(found[1] or found[3]), int(found[2] or total)
    return (bad, checked) if checked == total and 0.05 * total <= bad <= total else None


def _abnormal_input(reads, alert, run):
    """The summary faithfully reports its input, and that input is measurably wrong."""
    values, names = totals(reads), reads.layout
    if run.get("status") != "success" or type(values.get("raw_count")) is not int or type(run.get("rows_out")) is not int:
        return None
    faithful = totals_match(values) and values["raw_count"] == run["rows_out"]
    quote = json_fields(reads["totals"], ("day", "raw_count", "raw_total", "summary_total", "summary_count"))
    for row in active_pipeline(reads, alert):
        parsed = entry(row)
        if not parsed or parsed[0] != "WARN" or not quote:
            continue
        message, detail = parsed[2], ""
        moved, defect = _reported_ratio(message), _measured_defect(parsed[1], message, run)
        if not faithful:
            # The rows the check rejects are exactly the ones that no longer belong to this day.
            if defect and values["raw_count"] + defect[0] == run["rows_out"] == values.get("summary_count"):
                detail = f"{defect[0]} of {defect[1]} loaded rows hold wrong values, and exactly those rows no longer match the loaded day."
            elif defect and values["raw_count"] == defect[0] and values.get("day") != run.get("summary_day"):
                detail = (f"{defect[0]} of {defect[1]} loaded rows hold wrong values: exactly those rows are dated {values['day']} "
                          f"instead of {run.get('summary_day')}.")
            moved = defect = None
        if (values.get("day") and run.get("summary_day") and str(values["day"]) < str(run["summary_day"])
                and str(values["day"]) in message):
            detail = (f"The rows loaded for {run['summary_day']} are all dated {values['day']}, so an earlier delivery was reused as "
                      "stale duplicate input.")
        elif moved and abs(moved[0] - values["summary_total"]) <= 0.01 and not 0.2 <= moved[1] <= 5:
            detail = (f"The loaded rows themselves total {values['raw_total']}, {moved[1]:.0f}x the earlier value, so the outlier is in "
                      f"the delivered data and not in the summary query.")
            detail += _extreme_values(reads)
        elif defect:
            detail = (f"{defect[0]} of {defect[1]} loaded rows hold wrong values. The summary matches the loaded rows, so the defect is in "
                      "the delivered data and not in the summary query.")
        if detail:
            return Cause("data_quality", names.raw, f"{detail} The run's own check reported: {message.rstrip('.')}.",
                         [citation(reads["pipeline"], row, "A check in this run flagged the output."),
                          citation(reads["totals"], quote, "Recomputing from the loaded rows confirms the value.")],
                         event_time(row), mechanism="input:abnormal")
    return None


def _extreme_values(reads):
    """Describe a repeated extreme value in the delivered sample, when one is visible."""
    sample = next((result for slot, result in reads.items() if slot.startswith("sample-")
                   and result["args"].get("path") == reads.layout.input_file), None)
    rows = lines(sample)
    if len(rows) < 4:
        return ""
    try:
        table = list(csv.DictReader(rows, strict=True))
    except csv.Error:
        return ""
    for field in table[0]:
        try:
            numbers = [float(item[field]) for item in table]
        except (TypeError, ValueError, KeyError):
            continue
        middle = median(numbers)
        extreme = [text for item, value in zip(table, numbers) if middle > 0 and value > 50 * middle for text in [item[field]]]
        if extreme:
            return f" The sample shows {len(extreme)} outlier value(s) in {field}, for example {extreme[0]}."
    return ""


def general_candidates(reads, alert, run, reviews=()):
    """At most one explanation. Each branch needs two independent artifacts."""
    for reason in (lambda: _failed_run(reads, alert, run, reviews), lambda: _harmful_setting(reads, alert, run),
                   lambda: _wrong_destination(reads, alert, run),
                   lambda: _wrong_transform(reads, alert, run), lambda: _abnormal_input(reads, alert, run)):
        if cause := reason():
            return [cause]
    return []


def _claims_unproven_setting(cause, reads):
    """A configuration cause must rest on the configuration, a recorded change or a missing environment value."""
    if cause.domain != "infra_config" or re.search(r"environment|\benv\b", _words(cause.statement), re.I):
        return False
    calls = {ref["call_id"] for ref in cause.evidence}
    return not any(result["call_id"] in calls and (slot in {"config", "changes"} or slot.startswith(("settings-", "diff-")))
                   for slot, result in reads.items())


def still_useful(cause, slot):
    """Evidence worth reading before concluding, because it can sharpen or overturn the explanation."""
    if re.search(r"\sERROR\s", cause.evidence[0]["quote"]):
        code = re.search(r"\.(?:py|rb|js|ts|java|scala|go):\d+\b", cause.statement)
        return slot in {"config", "changes"} or bool(code) and (slot == "revision" or slot.startswith("diff-"))
    return cause.mechanism == "input:abnormal" and slot.startswith("sample-")


def _with_full_error(candidates, reads, alert, run):
    """Keep the step's own words next to a rule's shorter description, so no detail is lost."""
    found = terminal_failure(reads, alert, run)
    if not found:
        return candidates
    row, step, message, _ = found
    return [replace(item, statement=f"{item.statement} The {step} step reported: {message.rstrip('.')}.")
            if any(ref["quote"] == row for ref in item.evidence) and message.rstrip(".") not in item.statement else item for item in candidates]


def prefer_supported(candidates, reads, alert, run, reviews=()):
    """Add a general explanation only where the specific rules have none that the evidence confirms."""
    from agent.core.grounding import evaluate_cause
    general = general_candidates(reads, alert, run, reviews)
    if not general:
        return _with_full_error(candidates, reads, alert, run)
    cause = general[0]
    kept = [item for item in candidates if not _claims_unproven_setting(item, reads)]
    if cause.mechanism.startswith("setting:"):
        # The step names the setting it rejected, so its other wording describes the consequence.
        quote = cause.evidence[0]["quote"]
        kept = [item for item in kept if item.domain == "infra_config" or all(ref["quote"] != quote for ref in item.evidence)]
    found = terminal_failure(reads, alert, run)
    if found and max(read_failure(found[1], found[2], reads.layout).scores.values(), default=0) >= OVERRULE:
        # A single log line is all such a rule has, so the run-confirmed reading of the same line decides the class.
        quote = cause.evidence[0]["quote"]
        kept = [item for item in kept if item.domain == cause.domain or len(item.evidence) > 1 or item.evidence[0]["quote"] != quote]
    if any(evaluate_cause(item, reads, alert).confirmed for item in kept):
        return _with_full_error(kept, reads, alert, run)
    return general
