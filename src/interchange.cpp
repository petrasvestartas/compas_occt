// interchange.cpp - raw OCCT topology/geometry records for compas_occt.brep.interchange
// (the COMPAS BRep JSON interchange). Extraction returns plain dicts of numbers; building takes
// the validated, OCC-ready spec computed in Python and returns the native shapes plus the checks
// that need native access. The Python module owns all format logic.
#include "compas.h"
#include "occt.h"
#include <nanobind/stl/string.h>

#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Curve2d.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepClass3d.hxx>
#include <GeomAbs_CurveType.hxx>
#include <GeomAbs_SurfaceType.hxx>
#include <gp_Circ.hxx>
#include <gp_Circ2d.hxx>
#include <gp_Cone.hxx>
#include <gp_Sphere.hxx>
#include <gp_Cylinder.hxx>
#include <gp_Torus.hxx>
#include <gp_Pln.hxx>
#include <BRepTools.hxx>
#include <BRepTools_WireExplorer.hxx>
#include <Bnd_Box2d.hxx>
#include <BndLib_Add2dCurve.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_BSplineSurface.hxx>
#include <Geom_Circle.hxx>
#include <Geom_ConicalSurface.hxx>
#include <Geom_CylindricalSurface.hxx>
#include <Geom_Line.hxx>
#include <Geom_Plane.hxx>
#include <Geom_SphericalSurface.hxx>
#include <Geom_ToroidalSurface.hxx>
#include <Geom2d_BSplineCurve.hxx>
#include <Geom2d_Circle.hxx>
#include <Geom2d_Line.hxx>
#include <GeomAdaptor_Surface.hxx>
#include <TColStd_Array1OfInteger.hxx>
#include <TColStd_Array1OfReal.hxx>
#include <TColStd_Array2OfReal.hxx>
#include <TColgp_Array1OfPnt.hxx>
#include <TColgp_Array1OfPnt2d.hxx>
#include <TColgp_Array2OfPnt.hxx>
#include <TopExp.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopTools_IndexedMapOfShape.hxx>

#include <map>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

nb::list xyz(const gp_Pnt& p) { nb::list l; l.append(p.X()); l.append(p.Y()); l.append(p.Z()); return l; }
nb::list xyz(const gp_Dir& p) { nb::list l; l.append(p.X()); l.append(p.Y()); l.append(p.Z()); return l; }
nb::list xy(const gp_Pnt2d& p) { nb::list l; l.append(p.X()); l.append(p.Y()); return l; }
nb::list xy(const gp_Dir2d& p) { nb::list l; l.append(p.X()); l.append(p.Y()); return l; }

void ax3(nb::dict& r, const gp_Ax3& a) {
    r["location"] = xyz(a.Location()); r["xaxis"] = xyz(a.XDirection());
    r["yaxis"] = xyz(a.YDirection()); r["zaxis"] = xyz(a.Direction()); r["direct"] = a.Direct();
}

template <class Adaptor>  // BRepAdaptor_Surface or GeomAdaptor_Surface
nb::dict raw_surface(const Adaptor& a) {
    nb::dict r; GeomAbs_SurfaceType k = a.GetType(); r["type"] = int(k);
    switch (k) {
    case GeomAbs_Plane: ax3(r, a.Plane().Position()); break;
    case GeomAbs_Sphere: ax3(r, a.Sphere().Position()); r["radius"] = a.Sphere().Radius(); break;
    case GeomAbs_Cylinder: ax3(r, a.Cylinder().Position()); r["radius"] = a.Cylinder().Radius(); break;
    case GeomAbs_Cone: { gp_Cone c = a.Cone(); ax3(r, c.Position());
        r["semi_angle"] = c.SemiAngle(); r["ref_radius"] = c.RefRadius();
        r["first_v"] = a.FirstVParameter(); r["last_v"] = a.LastVParameter(); break; }
    case GeomAbs_Torus: ax3(r, a.Torus().Position());
        r["major_radius"] = a.Torus().MajorRadius(); r["minor_radius"] = a.Torus().MinorRadius(); break;
    case GeomAbs_BSplineSurface: {
        Handle(Geom_BSplineSurface) s = a.BSpline();
        bool pu = s->IsUPeriodic(), pv = s->IsVPeriodic();
        if (pu || pv) { s = Handle(Geom_BSplineSurface)::DownCast(s->Copy()); if (pu) s->SetUNotPeriodic(); if (pv) s->SetVNotPeriodic(); }
        r["periodic_u"] = pu; r["periodic_v"] = pv; r["degree_u"] = s->UDegree(); r["degree_v"] = s->VDegree();
        nb::list ku, mu, kv, mv, poles, weights;
        for (int i = 1; i <= s->NbUKnots(); ++i) { ku.append(s->UKnot(i)); mu.append(s->UMultiplicity(i)); }
        for (int i = 1; i <= s->NbVKnots(); ++i) { kv.append(s->VKnot(i)); mv.append(s->VMultiplicity(i)); }
        for (int u = 1; u <= s->NbUPoles(); ++u) {           // [u][v], Python transposes to COMPAS [v][u]
            nb::list prow, wrow;
            for (int v = 1; v <= s->NbVPoles(); ++v) { prow.append(xyz(s->Pole(u, v))); wrow.append(s->Weight(u, v)); }
            poles.append(prow); weights.append(wrow);
        }
        r["knots_u"] = ku; r["mults_u"] = mu; r["knots_v"] = kv; r["mults_v"] = mv; r["poles"] = poles; r["weights"] = weights;
        break; }
    default: break;  // Python raises NotImplementedError for other types
    }
    return r;
}

// 3D (BRepAdaptor_Curve) and 2D (BRepAdaptor_Curve2d) share the record shape; 2D points have 2 coords.
nb::dict raw_curve(const BRepAdaptor_Curve& a) {
    nb::dict r; GeomAbs_CurveType k = a.GetType(); double f = a.FirstParameter(), l = a.LastParameter();
    r["type"] = int(k); r["first"] = f; r["last"] = l;
    if (k == GeomAbs_Line) { r["start"] = xyz(a.Value(f)); r["end"] = xyz(a.Value(l)); }
    else if (k == GeomAbs_Circle) { gp_Circ c = a.Circle(); r["location"] = xyz(c.Location());
        r["xaxis"] = xyz(c.XAxis().Direction()); r["yaxis"] = xyz(c.YAxis().Direction()); r["radius"] = c.Radius(); }
    else if (k == GeomAbs_BSplineCurve) { Handle(Geom_BSplineCurve) b = a.BSpline();
        nb::list poles, w, kn, mu;
        for (int i = 1; i <= b->NbPoles(); ++i) { poles.append(xyz(b->Pole(i))); w.append(b->Weight(i)); }
        for (int i = 1; i <= b->NbKnots(); ++i) { kn.append(b->Knot(i)); mu.append(b->Multiplicity(i)); }
        r["periodic"] = b->IsPeriodic(); r["degree"] = b->Degree(); r["poles"] = poles; r["weights"] = w;
        r["knots"] = kn; r["mults"] = mu; r["reversed_sum"] = b->FirstParameter() + b->LastParameter(); }
    return r;
}
nb::dict raw_curve(const BRepAdaptor_Curve2d& a) {
    nb::dict r; GeomAbs_CurveType k = a.GetType(); double f = a.FirstParameter(), l = a.LastParameter();
    r["type"] = int(k); r["first"] = f; r["last"] = l;
    if (k == GeomAbs_Line) { r["start"] = xy(a.Value(f)); r["end"] = xy(a.Value(l)); }
    else if (k == GeomAbs_Circle) { gp_Circ2d c = a.Circle(); r["location"] = xy(c.Location());
        r["xaxis"] = xy(c.XAxis().Direction()); r["yaxis"] = xy(c.YAxis().Direction()); r["radius"] = c.Radius(); }
    else if (k == GeomAbs_BSplineCurve) { Handle(Geom2d_BSplineCurve) b = a.BSpline();
        nb::list poles, w, kn, mu;
        for (int i = 1; i <= b->NbPoles(); ++i) { poles.append(xy(b->Pole(i))); w.append(b->Weight(i)); }
        for (int i = 1; i <= b->NbKnots(); ++i) { kn.append(b->Knot(i)); mu.append(b->Multiplicity(i)); }
        r["periodic"] = b->IsPeriodic(); r["degree"] = b->Degree(); r["poles"] = poles; r["weights"] = w;
        r["knots"] = kn; r["mults"] = mu; r["reversed_sum"] = b->FirstParameter() + b->LastParameter(); }
    return r;
}

TopTools_IndexedMapOfShape index_of(const TopoDS_Shape& s, TopAbs_ShapeEnum k) { TopTools_IndexedMapOfShape m; TopExp::MapShapes(s, k, m); return m; }
nb::list shapes_of(const TopTools_IndexedMapOfShape& m) { nb::list l; for (int i = 1; i <= m.Extent(); ++i) l.append(nb::cast(Shape(m.FindKey(i)))); return l; }

}  // namespace

static nb::dict interchange_extract_component(const Shape& s) {
    const TopoDS_Shape& shape = s.shape;
    auto vmap = index_of(shape, TopAbs_VERTEX), emap = index_of(shape, TopAbs_EDGE), fmap = index_of(shape, TopAbs_FACE);
    nb::list vertices, edges, faces, shells;
    for (int i = 1; i <= vmap.Extent(); ++i) vertices.append(xyz(BRep_Tool::Pnt(TopoDS::Vertex(vmap(i)))));
    for (int i = 1; i <= emap.Extent(); ++i) {
        TopoDS_Edge e = TopoDS::Edge(emap(i));
        TopoDS_Vertex fv = TopExp::FirstVertex(e), lv = TopExp::LastVertex(e);
        double f, l; bool deg = BRep_Tool::Degenerated(e);
        nb::dict rec; rec["degenerated"] = deg; rec["has_curve3d"] = !BRep_Tool::Curve(e, f, l).IsNull();
        rec["first"] = fv.IsNull() ? -1 : vmap.FindIndex(fv) - 1; rec["last"] = lv.IsNull() ? -1 : vmap.FindIndex(lv) - 1;
        if (!deg) rec["curve"] = raw_curve(BRepAdaptor_Curve(e));
        edges.append(rec);
    }
    for (int i = 1; i <= fmap.Extent(); ++i) {
        TopoDS_Face face = TopoDS::Face(fmap(i).Oriented(TopAbs_FORWARD));
        TopoDS_Wire outer = BRepTools::OuterWire(face);
        Bnd_Box2d box; nb::list loops;
        for (TopoDS_Iterator it(face); it.More(); it.Next()) {
            TopoDS_Wire wire = TopoDS::Wire(it.Value()); nb::list trims;
            for (BRepTools_WireExplorer ex(wire, face); ex.More(); ex.Next()) {
                const TopoDS_Edge& e = ex.Current();
                BRepAdaptor_Curve2d a2(e, face);
                BndLib_Add2dCurve::AddOptimal(a2.Curve(), a2.FirstParameter(), a2.LastParameter(), 0.0, box);
                nb::dict t; t["edge"] = emap.FindIndex(e) - 1; t["orientation"] = int(e.Orientation()); t["curve"] = raw_curve(a2);
                trims.append(t);
            }
            nb::dict loop; loop["is_outer"] = wire.IsSame(outer); loop["nb_children"] = wire.NbChildren(); loop["trims"] = trims;
            loops.append(loop);
        }
        double u0, v0, u1, v1; box.Get(u0, v0, u1, v1);
        nb::dict rec; rec["orientation"] = int(fmap(i).Orientation()); rec["surface"] = raw_surface(BRepAdaptor_Surface(face));
        nb::list uvb; uvb.append(u0); uvb.append(v0); uvb.append(u1); uvb.append(v1); rec["uv_box"] = uvb; rec["loops"] = loops;
        faces.append(rec);
    }
    bool has_outer = false;
    if (shape.ShapeType() == TopAbs_SOLID) {
        TopoDS_Shell osh = BRepClass3d::OuterShell(TopoDS::Solid(shape));
        has_outer = !osh.IsNull();
        for (TopoDS_Iterator it(shape); it.More(); it.Next()) {
            nb::list ids; auto sf = index_of(it.Value(), TopAbs_FACE);
            for (int j = 1; j <= sf.Extent(); ++j) ids.append(fmap.FindIndex(sf(j)) - 1);
            nb::dict sh; sh["is_outer"] = has_outer && it.Value().IsSame(osh); sh["faces"] = ids; shells.append(sh);
        }
    }
    nb::dict out;
    out["vertices"] = vertices; out["vertex_shapes"] = shapes_of(vmap);
    out["edges"] = edges; out["edge_shapes"] = shapes_of(emap);
    out["faces"] = faces; out["face_shapes"] = shapes_of(fmap);
    out["shells"] = shells; out["has_outer_shell"] = has_outer;
    return out;
}

// ---------------------------------------------------------------- build
namespace {
template <class T> T get(const nb::dict& d, const char* k) { return nb::cast<T>(d[k]); }
using V = std::vector<double>;
gp_Pnt P(const V& v) { return gp_Pnt(v[0], v[1], v[2]); }
gp_Dir D(const V& v) { return gp_Dir(v[0], v[1], v[2]); }
gp_Ax3 ax3_of(const nb::dict& s) { return gp_Ax3(P(get<V>(s, "location")), D(get<V>(s, "zaxis")), D(get<V>(s, "xaxis"))); }
gp_Ax2 ax2_of(const nb::dict& s) { return gp_Ax2(P(get<V>(s, "location")), D(get<V>(s, "zaxis")), D(get<V>(s, "xaxis"))); }
TColStd_Array1OfReal reals(const V& v) { TColStd_Array1OfReal a(1, (int)v.size()); for (size_t i = 0; i < v.size(); ++i) a.SetValue(int(i) + 1, v[i]); return a; }
TColStd_Array1OfInteger ints(const std::vector<int>& v) { TColStd_Array1OfInteger a(1, (int)v.size()); for (size_t i = 0; i < v.size(); ++i) a.SetValue(int(i) + 1, v[i]); return a; }

Handle(Geom_Surface) make_surface(const nb::dict& s) {
    auto t = get<std::string>(s, "type");
    if (t == "plane") return new Geom_Plane(ax3_of(s));
    if (t == "sphere") return new Geom_SphericalSurface(ax3_of(s), get<double>(s, "radius"));
    if (t == "cylinder") return new Geom_CylindricalSurface(ax3_of(s), get<double>(s, "radius"));
    if (t == "cone") return new Geom_ConicalSurface(ax3_of(s), get<double>(s, "semi_angle"), get<double>(s, "radius"));
    if (t == "torus") return new Geom_ToroidalSurface(ax3_of(s), get<double>(s, "major_radius"), get<double>(s, "minor_radius"));
    auto P2 = get<std::vector<std::vector<V>>>(s, "poles"); auto W2 = get<std::vector<V>>(s, "weights");   // [u][v]
    int nu = (int)P2.size(), nv = (int)P2[0].size();
    TColgp_Array2OfPnt poles(1, nu, 1, nv); TColStd_Array2OfReal w(1, nu, 1, nv);
    for (int u = 0; u < nu; ++u) for (int v = 0; v < nv; ++v) { poles.SetValue(u + 1, v + 1, P(P2[u][v])); w.SetValue(u + 1, v + 1, W2[u][v]); }
    Handle(Geom_BSplineSurface) b = new Geom_BSplineSurface(poles, w, reals(get<V>(s, "knots_u")), reals(get<V>(s, "knots_v")),
        ints(get<std::vector<int>>(s, "mults_u")), ints(get<std::vector<int>>(s, "mults_v")), get<int>(s, "degree_u"), get<int>(s, "degree_v"), false, false);
    if (get<bool>(s, "periodic_u")) b->SetUPeriodic();
    if (get<bool>(s, "periodic_v")) b->SetVPeriodic();
    return b;
}
Handle(Geom_Curve) make_curve3d(const nb::dict& c) {
    auto t = get<std::string>(c, "type");
    if (t == "line") return new Geom_Line(P(get<V>(c, "origin")), D(get<V>(c, "direction")));
    if (t == "circle") return new Geom_Circle(ax2_of(c), get<double>(c, "radius"));
    auto pts = get<std::vector<V>>(c, "poles"); TColgp_Array1OfPnt poles(1, (int)pts.size());
    for (size_t i = 0; i < pts.size(); ++i) poles.SetValue(int(i) + 1, P(pts[i]));
    return new Geom_BSplineCurve(poles, reals(get<V>(c, "weights")), reals(get<V>(c, "knots")), ints(get<std::vector<int>>(c, "mults")), get<int>(c, "degree"), false);
}
Handle(Geom2d_Curve) make_curve2d(const nb::dict& c) {
    auto t = get<std::string>(c, "type");
    auto p2 = [](const V& v) { return gp_Pnt2d(v[0], v[1]); }; auto d2 = [](const V& v) { return gp_Dir2d(v[0], v[1]); };
    if (t == "line") return new Geom2d_Line(p2(get<V>(c, "origin")), d2(get<V>(c, "direction")));
    if (t == "circle") return new Geom2d_Circle(gp_Circ2d(gp_Ax22d(p2(get<V>(c, "location")), d2(get<V>(c, "xaxis")), d2(get<V>(c, "yaxis"))), get<double>(c, "radius")));
    auto pts = get<std::vector<V>>(c, "poles"); TColgp_Array1OfPnt2d poles(1, (int)pts.size());
    for (size_t i = 0; i < pts.size(); ++i) poles.SetValue(int(i) + 1, p2(pts[i]));
    return new Geom2d_BSplineCurve(poles, reals(get<V>(c, "weights")), reals(get<V>(c, "knots")), ints(get<std::vector<int>>(c, "mults")), get<int>(c, "degree"), false);
}
template <class F>
void check_lift(const Handle(Geom_Surface)& s, const Handle(Geom2d_Curve)& pc, double a, double b, F point_at, double tol) {
    for (int i = 0; i < 9; ++i) { double t = a + (b - a) * i / 8.0; gp_Pnt2d uv = pc->Value(t);
        if (s->Value(uv.X(), uv.Y()).Distance(point_at(t)) > tol) throw std::runtime_error("The OCC UV trim does not lift to its associated edge or pole."); }
}
}  // namespace

static nb::dict interchange_build_component(const nb::dict& spec) {
    BRep_Builder b; const double tol = get<double>(spec, "tolerance");
    std::vector<TopoDS_Vertex> vertices; std::vector<TopoDS_Edge> edges; std::vector<Handle(Geom_Curve)> curves; std::vector<TopoDS_Face> faces;
    for (auto p : get<std::vector<V>>(spec, "vertices")) { TopoDS_Vertex v; b.MakeVertex(v, P(p), tol); vertices.push_back(v); }
    nb::list edge_specs = nb::cast<nb::list>(spec["edges"]);
    for (nb::handle h : edge_specs) {
        nb::dict e = nb::cast<nb::dict>(h); auto vs = get<std::vector<int>>(e, "vertices"); auto dom = get<V>(e, "domain");
        Handle(Geom_Curve) c = make_curve3d(nb::cast<nb::dict>(e["curve"]));
        for (int k = 0; k < 2; ++k)
            if (c->Value(dom[k]).Distance(BRep_Tool::Pnt(vertices[vs[k]])) > tol) throw std::runtime_error("The OCC edge curve does not meet its declared vertex.");
        TopoDS_Edge edge = BRepBuilderAPI_MakeEdge(c, vertices[vs[0]], vertices[vs[1]], dom[0], dom[1]).Edge();
        b.UpdateEdge(edge, tol); edges.push_back(edge); curves.push_back(c);
    }
    nb::list infos;
    for (nb::handle hf : nb::cast<nb::list>(spec["faces"])) {
        nb::dict fs = nb::cast<nb::dict>(hf);
        Handle(Geom_Surface) surface = make_surface(nb::cast<nb::dict>(fs["surface"]));
        TopoDS_Face face; b.MakeFace(face, surface, tol);
        std::map<int, std::map<bool, Handle(Geom2d_Curve)>> uses; Bnd_Box2d box; TopoDS_Wire outer; bool has_outer = false;
        for (nb::handle hl : nb::cast<nb::list>(fs["loops"])) {
            nb::dict loop = nb::cast<nb::dict>(hl); TopoDS_Wire wire; b.MakeWire(wire);
            for (nb::handle ht : nb::cast<nb::list>(loop["trims"])) {
                nb::dict tr = nb::cast<nb::dict>(ht); auto dom = get<V>(tr, "domain"); bool rev = get<bool>(tr, "reversed"); int ei = get<int>(tr, "edge");
                Handle(Geom2d_Curve) pc = make_curve2d(nb::cast<nb::dict>(tr["pcurve"]));
                BndLib_Add2dCurve::AddOptimal(pc, dom[0], dom[1], 0.0, box);
                TopoDS_Edge edge;
                if (ei < 0) {
                    TopoDS_Vertex vx = vertices[get<int>(tr, "vertex")]; gp_Pnt p = BRep_Tool::Pnt(vx);
                    check_lift(surface, pc, dom[0], dom[1], [&](double) { return p; }, tol);
                    b.MakeEdge(edge); b.Add(edge, vx.Oriented(TopAbs_FORWARD)); b.Add(edge, vx.Oriented(TopAbs_REVERSED));
                    b.UpdateEdge(edge, pc, face, tol); b.Range(edge, face, dom[0], dom[1]);
                    b.Degenerated(edge, true); b.SameRange(edge, true); b.SameParameter(edge, true);
                } else {
                    const Handle(Geom_Curve)& c = curves[ei];
                    check_lift(surface, pc, dom[0], dom[1], [&](double t) { return c->Value(t); }, tol);
                    uses[ei][rev] = pc; edge = edges[ei];
                }
                b.Add(wire, rev ? TopoDS::Edge(edge.Reversed()) : edge);
            }
            wire.Closed(true); b.Add(face, wire);
            if (get<bool>(loop, "is_outer")) { outer = wire; has_outer = true; }
        }
        for (auto& [ei, pcs] : uses) {
            // OCC orders a face's two pcurves by forward, then reversed edge use.
            if (pcs.size() == 2) b.UpdateEdge(edges[ei], pcs[false], pcs[true], face, tol);
            else b.UpdateEdge(edges[ei], pcs.begin()->second, face, tol);
            auto dom = get<V>(nb::cast<nb::dict>(edge_specs[ei]), "domain");
            b.Range(edges[ei], face, dom[0], dom[1]);
        }
        double u0, v0, u1, v1; box.Get(u0, v0, u1, v1);
        nb::dict info; info["outer_matches"] = has_outer && BRepTools::OuterWire(face).IsSame(outer);
        nb::list uvb; uvb.append(u0); uvb.append(v0); uvb.append(u1); uvb.append(v1); info["uv_box"] = uvb; info["surface"] = raw_surface(GeomAdaptor_Surface(surface));
        infos.append(info);
        if (get<bool>(fs, "reverse")) face.Reverse();
        faces.push_back(face);
    }
    for (auto& e : edges) { b.SameRange(e, true); b.SameParameter(e, true); }

    nb::dict out; nb::list lv, le, lf;
    for (auto& v : vertices) lv.append(nb::cast(Shape(v)));
    for (auto& e : edges) le.append(nb::cast(Shape(e)));
    for (auto& f : faces) lf.append(nb::cast(Shape(f)));
    out["vertices"] = lv; out["edges"] = le; out["faces"] = lf; out["faces_info"] = infos; out["outer_shell_matches"] = true;
    if (get<std::string>(spec, "kind") == "solid") {
        TopoDS_Solid solid; b.MakeSolid(solid); TopoDS_Shell outer; bool has_outer = false;
        for (nb::handle hs : nb::cast<nb::list>(spec["shells"])) {
            nb::dict sh = nb::cast<nb::dict>(hs); TopoDS_Shell shell; b.MakeShell(shell);
            for (int i : get<std::vector<int>>(sh, "faces")) b.Add(shell, faces[i]);
            shell.Closed(true); b.Add(solid, shell);
            if (get<bool>(sh, "is_outer")) { outer = shell; has_outer = true; }
        }
        out["outer_shell_matches"] = has_outer && BRepClass3d::OuterShell(solid).IsSame(outer);
        out["shape"] = nb::cast(Shape(solid));
    } else {
        if (faces.size() != 1) throw std::runtime_error("A face component requires exactly one face.");
        out["shape"] = nb::cast(Shape(faces[0]));
    }
    return out;
}

void register_interchange(nb::module_& m) {
    m.def("interchange_extract_component", &interchange_extract_component, "shape"_a);
    m.def("interchange_build_component", &interchange_build_component, "spec"_a);
}
