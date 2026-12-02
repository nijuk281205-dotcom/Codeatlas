import os, sys, tempfile, textwrap, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.analyzer import analyze_directory
from app.graph import CodeGraph
from app.architecture import reconstruct, classify
from app import explain as ex, qa, service

SAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples", "shop")


def make(files):
    d = tempfile.mkdtemp()
    for name, src in files.items():
        p = os.path.join(d, name); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh: fh.write(textwrap.dedent(src))
    return CodeGraph(analyze_directory(d))


class AnalyzerTests(unittest.TestCase):
    def test_extracts_symbols(self):
        cg = make({"a.py": "class A:\n    def m(self, x):\n        '''doc'''\n        if x: return 1\n        return 2\ndef f(): pass\n"})
        self.assertIn("a.A.m", cg.p.funcs); self.assertIn("a.f", cg.p.funcs)
        self.assertEqual(cg.p.funcs["a.A.m"].complexity, 2); self.assertEqual(cg.p.funcs["a.A.m"].doc, "doc")

    def test_syntax_error_is_reported_not_fatal(self):
        cg = make({"ok.py": "def f(): pass\n", "bad.py": "def (:\n"})
        self.assertEqual(len(cg.p.errors), 1); self.assertIn("ok.f", cg.p.funcs)

    def test_boolean_operators_raise_complexity(self):
        cg = make({"a.py": "def f(a,b,c):\n    return a and b or c\n"})
        self.assertEqual(cg.p.funcs["a.f"].complexity, 3)


class ResolutionTests(unittest.TestCase):
    def test_imports_aliases_and_relative(self):
        cg = make({"pkg/__init__.py": "", "pkg/util.py": "def helper(): pass\n",
                   "pkg/core.py": "from .util import helper as h\nimport pkg.util as u\ndef run():\n    h()\n    u.helper()\n"})
        self.assertTrue(cg.calls.has_edge("pkg.core.run", "pkg.util.helper"))
        self.assertEqual(cg.calls["pkg.core.run"]["pkg.util.helper"]["confidence"], "exact")

    def test_self_and_inheritance(self):
        cg = make({"a.py": "class B:\n    def base(self): pass\nclass C(B):\n    def go(self):\n        self.base()\n"})
        self.assertTrue(cg.calls.has_edge("a.C.go", "a.B.base"))

    def test_type_inference_from_constructor_and_annotation(self):
        cg = make({"a.py": "class R:\n    def save(self): pass\nclass S:\n    def __init__(self, r: R):\n        self.r = r\n    def go(self):\n        self.r.save()\ndef f():\n    x = R()\n    x.save()\n"})
        self.assertTrue(cg.calls.has_edge("a.S.go", "a.R.save")); self.assertTrue(cg.calls.has_edge("a.f", "a.R.save"))

    def test_constructor_call_targets_init(self):
        cg = make({"a.py": "class K:\n    def __init__(self): pass\ndef f():\n    K()\n"})
        self.assertTrue(cg.calls.has_edge("a.f", "a.K.__init__"))

    def test_external_calls_are_not_edges(self):
        cg = make({"a.py": "import os\ndef f():\n    os.path.join('a')\n"})
        self.assertEqual(cg.calls.number_of_edges(), 0)

    def test_heuristic_edge_is_marked(self):
        cg = make({"a.py": "class Q:\n    def unique_name(self): pass\ndef f(thing):\n    thing.unique_name()\n"})
        self.assertEqual(cg.calls["a.f"]["a.Q.unique_name"]["confidence"], "heuristic")


class AnalysisTests(unittest.TestCase):
    def setUp(self): self.cg = CodeGraph(analyze_directory(SAMPLE))

    def test_impact_is_reverse_reachability(self):
        r = self.cg.impact("repository.ProductRepository.find")
        names = {a["qname"] for a in r["affected"]}
        self.assertIn("services.CheckoutService.checkout", names); self.assertNotIn("utils.money", names)

    def test_dead_code(self):
        self.assertIn("utils.unused_helper", self.cg.dead_functions())

    def test_feature_trace(self):
        self.assertIn("services.apply_discount", self.cg.trace_feature("discount")["nodes"])

    def test_architecture_layers_and_no_violations(self):
        a = reconstruct(self.cg)
        self.assertEqual(a["violations"], []); self.assertIn("services", a["layers"]["Business"])

    def test_layer_violation_and_cycle_detected(self):
        cg = make({"models.py": "from routes import go\ndef m(): go()\n", "routes.py": "from models import m\ndef go(): pass\ndef r(): m()\n"})
        a = reconstruct(cg)
        self.assertTrue(a["violations"]); self.assertTrue(a["cycles"])

    def test_classify(self):
        self.assertEqual(classify("app.views.home"), "Presentation"); self.assertEqual(classify("tests.test_x"), "Tests")


class ExplainQaTests(unittest.TestCase):
    def setUp(self): self.cg = CodeGraph(analyze_directory(SAMPLE))

    def test_heuristic_is_fully_grounded(self):
        for q in self.cg.p.funcs:
            v = ex.explain(self.cg, q, "heuristic")["verification"]
            self.assertEqual(v["unsupported"], [])

    def test_verifier_catches_hallucination(self):
        v = ex.verify(self.cg, "services.apply_discount", {"calls": ["send_email"], "called_by": []})
        self.assertEqual(v["precision"], 0.0); self.assertEqual(v["unsupported"], ["send_email"])

    def test_json_parse_tolerates_noise(self):
        r = ex.parse_json('Sure! {"summary": "x", "calls": ["a"], "called_by": []} done')
        self.assertEqual(r["calls"], ["a"])

    def test_qa_intents(self):
        self.assertIn("reduce_stock", qa.ask(self.cg, "who calls find")["answer"])
        self.assertIn("unused_helper", qa.ask(self.cg, "show dead code")["answer"])
        self.assertIn("apply_discount", qa.ask(self.cg, "how are discounts handled")["answer"])


class ServiceTests(unittest.TestCase):
    def test_zip_slip_rejected(self):
        import io, zipfile
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z: z.writestr("../evil.py", "x=1")
        with self.assertRaises(ValueError): service.from_zip("x.zip", b.getvalue())

    def test_pasted_code_is_analysed(self):
        a = service.from_code("def helper():\n    return 1\n\ndef main():\n    return helper()\n", "my demo.py")
        self.assertIn("my_demo.main", a.cg.p.funcs); self.assertTrue(a.cg.calls.has_edge("my_demo.main", "my_demo.helper"))
        service.PROJECTS.pop(a.id, None)

    def test_pasted_code_errors_are_friendly(self):
        with self.assertRaises(ValueError) as c: service.from_code("def broken(:\n    pass\n")
        self.assertIn("line 1", str(c.exception))
        with self.assertRaises(ValueError): service.from_code("   \n")
        with self.assertRaises(ValueError): service.from_code("x = 1\n" * 100_000)

    def test_github_url_validation(self):
        with self.assertRaises(ValueError): service.from_github("https://evil.com/x/y; rm -rf /")


if __name__ == "__main__":
    unittest.main()


class EvictionTests(unittest.TestCase):
    def test_old_projects_are_evicted_and_cleaned(self):
        service.PROJECTS.clear(); old_max = service.MAX_PROJECTS; service.MAX_PROJECTS = 2
        try:
            made = [service.from_files([("a.py", b"def f(): pass\n")]) for _ in range(3)]
            self.assertEqual(len(service.PROJECTS), 2)
            self.assertNotIn(made[0].id, service.PROJECTS); self.assertFalse(os.path.exists(made[0].workdir))
        finally:
            service.MAX_PROJECTS = old_max
