"""Brython bindings for the shared C++ tracer. Included after its Python modules."""
from browser import self as _host
from javascript import JSON as _json


def prepare_cpp(request):
    global _run
    try:
        _run = Submission(json.loads(str(request)))
    except (KeyError, TypeError, ValueError, IndexError) as error:
        return _json.stringify(dict(messages=[dict(type="done", status="input", message=str(error))]))
    return _json.stringify(dict(messages=_run.messages, source=None if _run.done else _run.driver.source))


def observe_cpp(text, output):
    trace = _run.trace
    trace.stdout = str(output)
    old = len(trace.frames)
    trace.record(json.loads(str(text)))
    if len(trace.frames) != old:
        return _json.stringify(trace.frames[-1], _host.cppScalar)
    return ""


def finish_cpp(code, output):
    global _run
    _run.trace.stdout = str(output)
    verdict = _run.outcome(int(code))
    _run = None
    return _json.stringify(verdict, _host.cppScalar)


_host.prepareCpp = prepare_cpp
_host.observeCpp = observe_cpp
_host.finishCpp = finish_cpp
