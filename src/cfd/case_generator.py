"""
OpenFOAM v2412 3D Multiphase VOF (interFoam + cyclicAMI + kOmegaSST) Case Generator & Postprocessor.
Refactored cleanly from setup_openfoam_prop_case.py and run_multipoint_cfd_matrix.py.

MANDATORY SAFETY & CONSISTENCY INVARIANT:
  close_hub_bore is ALWAYS enforced unconditionally (plug_hub_bore_tris) when writing
  constant/triSurface/propeller.stl so every propeller has its central shaft bore closed.
"""
import os
import math
import shutil
import numpy as np

from src.core.constants import RHO_WATER, MESH_QUALITY_PRESETS
from src.geometry.hub_closer import export_ascii_stl_m_closed_hub


def _wfile(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="\n", encoding="utf-8") as f:
        f.write(content.lstrip("\n"))


def create_openfoam_v2412_case(
    case_dir: str,
    aligned_tris_mm: np.ndarray,
    speed_kmh: float = 128.0,
    rpm_prop: float = 9000.0,
    rot_sign: int = -1,
    n_procs: int = 6,
    end_time_s: float = 0.00670,
    waterline_y_m: float = 0.0,
    yaw_deg: float = 0.0,
    mesh_quality: str = "standard",
    reuse_polymesh_from: str | None = None,
) -> dict:
    """
    Generate complete OpenFOAM v2412 transient interFoam + cyclicAMI case directory.
    Hub bore closing is ALWAYS executed unconditionally (never optional).
    """
    if os.path.exists(case_dir):
        shutil.rmtree(case_dir, ignore_errors=True)
    os.makedirs(case_dir, exist_ok=True)

    q_cfg = MESH_QUALITY_PRESETS.get(mesh_quality, MESH_QUALITY_PRESETS["standard"])
    stl_m_path = os.path.join(case_dir, "constant", "triSurface", "propeller.stl")

    # ALWAYS enforce closed hub bore!
    stl_info = export_ascii_stl_m_closed_hub(aligned_tris_mm, stl_m_path, solid_name="propeller")

    # Dynamically size rotating AMI cylinder & wake cylinder to enclose custom/larger propellers safely
    pts_m = np.asarray(aligned_tris_mm, dtype=np.float64).reshape(-1, 3) * 1e-3
    r_prop_m = float(np.max(np.hypot(pts_m[:, 0], pts_m[:, 1]))) if len(pts_m) else 0.084
    z_min_m = float(np.min(pts_m[:, 2])) if len(pts_m) else -0.025
    z_max_m = float(np.max(pts_m[:, 2])) if len(pts_m) else 0.045
    ami_r = max(0.104, round(r_prop_m + 0.018, 4))
    ami_z1 = min(-0.042, round(z_min_m - 0.016, 4))
    ami_z2 = max(0.068, round(z_max_m + 0.020, 4))
    wake_r = max(0.125, round(ami_r + 0.022, 4))

    reused = False
    if reuse_polymesh_from and os.path.isdir(os.path.join(reuse_polymesh_from, "constant", "polyMesh")):
        shutil.copytree(
            os.path.join(reuse_polymesh_from, "constant", "polyMesh"),
            os.path.join(case_dir, "constant", "polyMesh"),
        )
        reused = True

    boat_speed_ms = float(speed_kmh) / 3.6
    omega = rot_sign * 2.0 * math.pi * (float(rpm_prop) / 60.0)
    yaw_rad = math.radians(float(yaw_deg))
    Ux_in = boat_speed_ms * math.sin(yaw_rad)
    Uz_in = -boat_speed_ms * math.cos(yaw_rad)
    U_vec_str = f"({Ux_in:.4f} 0 {Uz_in:.4f})"
    has_yaw = abs(yaw_deg) > 1e-6

    k_in = 1.5 * (0.02 * boat_speed_ms) ** 2
    omega_in = (k_in ** 0.5) / (0.09 ** 0.25 * 0.015)
    write_interval_s = max(1e-4, float(end_time_s) / 2.0)

    nx, ny, nz = q_cfg["block_nx"], q_cfg["block_ny"], q_cfg["block_nz"]
    p0, p1 = q_cfg["prop_level"]
    f_lvl = q_cfg["feature_level"]
    a_lvl = q_cfg["ami_level"]

    # Proportional vertical cell split + matched grading across waterline_y_m so cell heights
    # above and below the waterline stay smooth inside amiCylinder (prevents zero-weight
    # cyclicAMI faces and GAMG divergence on high-lift points such as E_lift45).
    y_min_dom, y_max_dom = -0.32, 0.32
    wl_clamped = max(y_min_dom + 0.06, min(y_max_dom - 0.06, float(waterline_y_m)))
    total_ny = max(8, 2 * int(ny))
    ny_bot = max(4, min(total_ny - 4, int(round(total_ny * (wl_clamped - y_min_dom) / (y_max_dom - y_min_dom)))))
    ny_top = total_ny - ny_bot
    if abs(float(waterline_y_m)) > 0.015:
        g_bot, g_top = 0.50, 2.00
    else:
        g_bot, g_top = 0.35, 2.85

    sides_block = """
    sides
    {
        type slip;
        faces
        (
            (0 1 7 6)
            (0 6 9 3)
            (3 9 10 4)
            (1 2 8 7)
            (2 5 11 8)
        );
    }""" if not has_yaw else ("""
    bottom
    {
        type slip;
        faces
        (
            (0 1 7 6)
        );
    }
    sideInletWater
    {
        type patch;
        faces
        (
            (0 6 9 3)
        );
    }
    sideInletAir
    {
        type patch;
        faces
        (
            (3 9 10 4)
        );
    }
    sideOutlet
    {
        type patch;
        faces
        (
            (1 2 8 7)
            (2 5 11 8)
        );
    }""" if yaw_deg > 0 else """
    bottom
    {
        type slip;
        faces
        (
            (0 1 7 6)
        );
    }
    sideInletWater
    {
        type patch;
        faces
        (
            (1 2 8 7)
        );
    }
    sideInletAir
    {
        type patch;
        faces
        (
            (2 5 11 8)
        );
    }
    sideOutlet
    {
        type patch;
        faces
        (
            (0 6 9 3)
            (3 9 10 4)
        );
    }""")

    # 1. blockMeshDict
    _wfile(os.path.join(case_dir, "system", "blockMeshDict"), f"""
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      blockMeshDict;
}}

scale 1;

vertices
(
    (-0.36 -0.32 -0.56) // 0
    ( 0.36 -0.32 -0.56) // 1
    ( 0.36 {waterline_y_m:.4f} -0.56) // 2
    (-0.36 {waterline_y_m:.4f} -0.56) // 3
    (-0.36  0.32 -0.56) // 4
    ( 0.36  0.32 -0.56) // 5
    (-0.36 -0.32  0.32) // 6
    ( 0.36 -0.32  0.32) // 7
    ( 0.36 {waterline_y_m:.4f}  0.32) // 8
    (-0.36 {waterline_y_m:.4f}  0.32) // 9
    (-0.36  0.32  0.32) // 10
    ( 0.36  0.32  0.32) // 11
);

blocks
(
    hex (0 1 2 3 6 7 8 9) ({nx} {ny_bot} {nz}) simpleGrading (1 {g_bot:.2f} 1)
    hex (3 2 5 4 9 8 11 10) ({nx} {ny_top} {nz}) simpleGrading (1 {g_top:.2f} 1)
);

edges ( );

boundary
(
    inletWater {{ type patch; faces ( (6 7 8 9) ); }}
    inletAir   {{ type patch; faces ( (9 8 11 10) ); }}
    outlet     {{ type patch; faces ( (0 3 2 1) (3 4 5 2) ); }}
    atmosphere {{ type patch; faces ( (4 10 11 5) ); }}{sides_block}
);

mergePatchPairs ( );
""")

    # 2. surfaceFeatureExtractDict
    _wfile(os.path.join(case_dir, "system", "surfaceFeatureExtractDict"), """
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      surfaceFeatureExtractDict;
}

propeller.stl
{
    extractionMethod    extractFromSurface;
    extractFromSurfaceCoeffs
    {
        includedAngle   150;
    }
    writeObj            no;
}
""")

    # 3. snappyHexMeshDict
    _wfile(os.path.join(case_dir, "system", "snappyHexMeshDict"), f"""
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      snappyHexMeshDict;
}}

castellatedMesh true;
snap            true;
addLayers       false;

geometry
{{
    propeller.stl
    {{
        type triSurfaceMesh;
        name propeller;
    }}
    amiCylinder
    {{
        type searchableCylinder;
        point1 (0 0 {ami_z1:.4f});
        point2 (0 0 {ami_z2:.4f});
        radius {ami_r:.4f};
    }}
    freeSurfaceBox
    {{
        type searchableBox;
        min (-0.28 {waterline_y_m - 0.035:.4f} -0.45);
        max ( 0.28 {waterline_y_m + 0.035:.4f}  0.22);
    }}
    wakeCylinder
    {{
        type searchableCylinder;
        point1 (0 0 -0.36);
        point2 (0 0  {max(0.10, ami_z2 + 0.03):.4f});
        radius {wake_r:.4f};
    }}
}};

castellatedMeshControls
{{
    maxLocalCells       1500000;
    maxGlobalCells      4000000;
    minRefinementCells  10;
    maxLoadUnbalance    0.10;
    nCellsBetweenLevels 2;
    features ( {{ file "propeller.eMesh"; level {f_lvl}; }} );
    refinementSurfaces
    {{
        propeller {{ level ({p0} {p1}); patchInfo {{ type wall; }} }}
        amiCylinder
        {{
            level ({a_lvl} {a_lvl});
            faceType internal;
            cellZone rotatingZone;
            faceZone amiFaces;
            cellZoneInside inside;
        }}
    }}
    resolveFeatureAngle 35;
    refinementRegions
    {{
        amiCylinder {{ mode inside; levels ((1E15 {a_lvl})); }}
        wakeCylinder {{ mode inside; levels ((1E15 1)); }}
        freeSurfaceBox {{ mode inside; levels ((1E15 1)); }}
    }}
    locationInMesh (0.25 0.20 0.20);
    allowFreeStandingZoneFaces true;
}}

snapControls
{{
    nSmoothPatch    3;
    tolerance       2.0;
    nSolveIter      60;
    nRelaxIter      5;
    nFeatureSnapIter 8;
    implicitFeatureSnap false;
    explicitFeatureSnap true;
    multiRegionFeatureSnap false;
}}

addLayersControls
{{
    relativeSizes true;
    layers {{ }}
    expansionRatio 1.2;
    finalLayerThickness 0.3;
    minThickness 0.1;
    nGrow 0;
    featureAngle 60;
    nRelaxIter 3;
    nSmoothSurfaceNormals 1;
    nSmoothNormals 3;
    nSmoothThickness 10;
    maxFaceThicknessRatio 0.5;
    maxThicknessToMedialRatio 0.3;
    minMedialAxisAngle 90;
    nBufferCellsNoExtrude 0;
    nLayerIter 30;
}}

meshQualityControls
{{
    maxNonOrtho 65;
    maxBoundarySkewness 4;
    maxInternalSkewness 4;
    maxConcave 80;
    minVol 1e-13;
    minTetQuality -1e30;
    minArea -1;
    minTwist 0.02;
    minDeterminant 0.001;
    minFaceWeight 0.02;
    minVolRatio 0.01;
    minTriangleTwist -1;
    nSmoothScale 4;
    errorReduction 0.75;
}}

writeFlags ( scalarLevels layerSets layerFields );
mergeTolerance 1e-6;
""")

    # 4. createBafflesDict
    _wfile(os.path.join(case_dir, "system", "createBafflesDict"), """
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      createBafflesDict;
}

internalFacesOnly true;

baffles
{
    AMI
    {
        type        faceZone;
        zoneName    amiFaces;
        patches
        {
            master
            {
                name                AMI1;
                type                cyclicAMI;
                matchTolerance      0.001;
                lowWeightCorrection 0.2;
                neighbourPatch      AMI2;
                transform           noOrdering;
            }
            slave
            {
                name                AMI2;
                type                cyclicAMI;
                matchTolerance      0.001;
                lowWeightCorrection 0.2;
                neighbourPatch      AMI1;
                transform           noOrdering;
            }
        }
    }
}
""")

    # 5. constant files
    _wfile(os.path.join(case_dir, "constant", "dynamicMeshDict"), f"""
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      dynamicMeshDict;
}}

dynamicFvMesh   dynamicMotionSolverFvMesh;
motionSolverLibs ("libfvMotionSolvers.so");
motionSolver    solidBody;

solidBodyCoeffs
{{
    cellZone        rotatingZone;
    solidBodyMotionFunction rotatingMotion;
    rotatingMotionCoeffs
    {{
        origin      (0 0 0);
        axis        (0 0 1);
        omega       constant {omega:.6f};
    }}
}}
""")

    _wfile(os.path.join(case_dir, "constant", "transportProperties"), """
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      transportProperties;
}

phases (water air);
water { transportModel Newtonian; nu 1.004e-06; rho 998.2; }
air   { transportModel Newtonian; nu 1.51e-05;  rho 1.205; }
sigma 0.0728;
""")

    _wfile(os.path.join(case_dir, "constant", "turbulenceProperties"), """
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      turbulenceProperties;
}

simulationType RAS;
RAS { RASModel kOmegaSST; turbulence on; printCoeffs on; }
""")

    _wfile(os.path.join(case_dir, "constant", "g"), """
FoamFile
{
    version     2.0;
    format      ascii;
    class       uniformDimensionedVectorField;
    object      g;
}

dimensions [0 1 -2 0 0 0 0];
value      (0 -9.81 0);
""")

    _wfile(os.path.join(case_dir, "system", "setFieldsDict"), f"""
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      setFieldsDict;
}}

defaultFieldValues ( volScalarFieldValue alpha.water 0 );
regions
(
    boxToCell
    {{
        box (-10 -10 -10) (10 {waterline_y_m:.6f} 10);
        fieldValues ( volScalarFieldValue alpha.water 1 );
    }}
);
""")

    # 6. Initial Conditions in 0/
    alpha_sides = (
        "    sides { type zeroGradient; }"
        if not has_yaw
        else "    bottom { type zeroGradient; }\n    sideInletWater { type fixedValue; value uniform 1; }\n    sideInletAir { type fixedValue; value uniform 0; }\n    sideOutlet { type zeroGradient; }"
    )
    _wfile(os.path.join(case_dir, "0", "alpha.water"), f"""
FoamFile {{ version 2.0; format ascii; class volScalarField; object alpha.water; }}
dimensions [0 0 0 0 0 0 0];
internalField uniform 0;
boundaryField
{{
    inletWater {{ type fixedValue; value uniform 1; }}
    inletAir   {{ type fixedValue; value uniform 0; }}
    outlet     {{ type zeroGradient; }}
    atmosphere {{ type inletOutlet; inletValue uniform 0; value uniform 0; }}
{alpha_sides}
    propeller  {{ type zeroGradient; }}
    "AMI.*"    {{ type cyclicAMI; }}
}}
""")

    u_sides = (
        "    sides { type slip; }"
        if not has_yaw
        else f"    bottom {{ type slip; }}\n    sideInletWater {{ type fixedValue; value uniform {U_vec_str}; }}\n    sideInletAir {{ type fixedValue; value uniform {U_vec_str}; }}\n    sideOutlet {{ type inletOutlet; inletValue uniform {U_vec_str}; value uniform {U_vec_str}; }}"
    )
    _wfile(os.path.join(case_dir, "0", "U"), f"""
FoamFile {{ version 2.0; format ascii; class volVectorField; object U; }}
dimensions [0 1 -1 0 0 0 0];
internalField uniform {U_vec_str};
boundaryField
{{
    inletWater {{ type fixedValue; value uniform {U_vec_str}; }}
    inletAir   {{ type fixedValue; value uniform {U_vec_str}; }}
    outlet     {{ type inletOutlet; inletValue uniform {U_vec_str}; value uniform {U_vec_str}; }}
    atmosphere {{ type pressureInletOutletVelocity; value uniform {U_vec_str}; }}
{u_sides}
    propeller  {{ type movingWallVelocity; value uniform (0 0 0); }}
    "AMI.*"    {{ type cyclicAMI; }}
}}
""")

    p_sides = (
        "    sides { type fixedFluxPressure; value uniform 0; }"
        if not has_yaw
        else "    bottom { type fixedFluxPressure; value uniform 0; }\n    sideInletWater { type fixedFluxPressure; value uniform 0; }\n    sideInletAir { type fixedFluxPressure; value uniform 0; }\n    sideOutlet { type fixedValue; value uniform 0; }"
    )
    _wfile(os.path.join(case_dir, "0", "p_rgh"), f"""
FoamFile {{ version 2.0; format ascii; class volScalarField; object p_rgh; }}
dimensions [1 -1 -2 0 0 0 0];
internalField uniform 0;
boundaryField
{{
    inletWater {{ type fixedFluxPressure; value uniform 0; }}
    inletAir   {{ type fixedFluxPressure; value uniform 0; }}
    outlet     {{ type fixedValue; value uniform 0; }}
    atmosphere {{ type totalPressure; p0 uniform 0; value uniform 0; }}
{p_sides}
    propeller  {{ type fixedFluxPressure; value uniform 0; }}
    "AMI.*"    {{ type cyclicAMI; }}
}}
""")

    k_sides = (
        "    sides { type slip; }"
        if not has_yaw
        else f"    bottom {{ type slip; }}\n    sideInletWater {{ type fixedValue; value uniform {k_in:.5f}; }}\n    sideInletAir {{ type fixedValue; value uniform {k_in:.5f}; }}\n    sideOutlet {{ type inletOutlet; inletValue uniform {k_in:.5f}; value uniform {k_in:.5f}; }}"
    )
    _wfile(os.path.join(case_dir, "0", "k"), f"""
FoamFile {{ version 2.0; format ascii; class volScalarField; object k; }}
dimensions [0 2 -2 0 0 0 0];
internalField uniform {k_in:.5f};
boundaryField
{{
    inletWater {{ type fixedValue; value uniform {k_in:.5f}; }}
    inletAir   {{ type fixedValue; value uniform {k_in:.5f}; }}
    outlet     {{ type inletOutlet; inletValue uniform {k_in:.5f}; value uniform {k_in:.5f}; }}
    atmosphere {{ type inletOutlet; inletValue uniform {k_in:.5f}; value uniform {k_in:.5f}; }}
{k_sides}
    propeller  {{ type kqRWallFunction; value uniform {k_in:.5f}; }}
    "AMI.*"    {{ type cyclicAMI; }}
}}
""")

    om_sides = (
        "    sides { type slip; }"
        if not has_yaw
        else f"    bottom {{ type slip; }}\n    sideInletWater {{ type fixedValue; value uniform {omega_in:.3f}; }}\n    sideInletAir {{ type fixedValue; value uniform {omega_in:.3f}; }}\n    sideOutlet {{ type inletOutlet; inletValue uniform {omega_in:.3f}; value uniform {omega_in:.3f}; }}"
    )
    _wfile(os.path.join(case_dir, "0", "omega"), f"""
FoamFile {{ version 2.0; format ascii; class volScalarField; object omega; }}
dimensions [0 0 -1 0 0 0 0];
internalField uniform {omega_in:.3f};
boundaryField
{{
    inletWater {{ type fixedValue; value uniform {omega_in:.3f}; }}
    inletAir   {{ type fixedValue; value uniform {omega_in:.3f}; }}
    outlet     {{ type inletOutlet; inletValue uniform {omega_in:.3f}; value uniform {omega_in:.3f}; }}
    atmosphere {{ type inletOutlet; inletValue uniform {omega_in:.3f}; value uniform {omega_in:.3f}; }}
{om_sides}
    propeller  {{ type omegaWallFunction; value uniform {omega_in:.3f}; }}
    "AMI.*"    {{ type cyclicAMI; }}
}}
""")

    nut_sides = (
        "    sides { type slip; }"
        if not has_yaw
        else "    bottom { type slip; }\n    sideInletWater { type calculated; value uniform 0; }\n    sideInletAir { type calculated; value uniform 0; }\n    sideOutlet { type calculated; value uniform 0; }"
    )
    _wfile(os.path.join(case_dir, "0", "nut"), f"""
FoamFile {{ version 2.0; format ascii; class volScalarField; object nut; }}
dimensions [0 2 -1 0 0 0 0];
internalField uniform 0;
boundaryField
{{
    inletWater {{ type calculated; value uniform 0; }}
    inletAir   {{ type calculated; value uniform 0; }}
    outlet     {{ type calculated; value uniform 0; }}
    atmosphere {{ type calculated; value uniform 0; }}
{nut_sides}
    propeller  {{ type nutkWallFunction; value uniform 0; }}
    "AMI.*"    {{ type cyclicAMI; }}
}}
""")

    # 7. system/controlDict, fvSchemes, fvSolution, decomposeParDict
    _wfile(os.path.join(case_dir, "system", "controlDict"), f"""
FoamFile {{ version 2.0; format ascii; class dictionary; object controlDict; }}
application     interFoam;
startFrom       latestTime;
startTime       0;
stopAt          endTime;
endTime         {end_time_s:.6f};
deltaT          2e-6;
writeControl    adjustableRunTime;
writeInterval   {write_interval_s:.6f};
purgeWrite      0;
writeFormat     binary;
writePrecision  7;
writeCompression off;
timeFormat      general;
timePrecision   6;
runTimeModifiable yes;
adjustTimeStep  yes;
maxCo           {q_cfg['max_co']:.2f};
maxAlphaCo      1.0;
maxDeltaT       1.5e-5;

functions
{{
    propellerForces
    {{
        type            forces;
        libs            (forces);
        writeControl    timeStep;
        writeInterval   1;
        patches         (propeller);
        rho             rho;
        log             false;
        CofR            (0 0 0);
    }}
}}
""")

    _wfile(os.path.join(case_dir, "system", "fvSchemes"), """
FoamFile { version 2.0; format ascii; class dictionary; object fvSchemes; }
ddtSchemes { default Euler; }
gradSchemes { default cellLimited Gauss linear 1; }
divSchemes
{
    div(rhoPhi,U)       Gauss upwind;
    div(phi,alpha)      Gauss vanLeer;
    div(phirb,alpha)    Gauss linear;
    div(phi,k)          Gauss upwind;
    div(phi,omega)      Gauss upwind;
    div(((rho*nuEff)*dev2(T(grad(U))))) Gauss linear;
}
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
wallDist { method meshWave; }
""")

    _wfile(os.path.join(case_dir, "system", "fvSolution"), """
FoamFile { version 2.0; format ascii; class dictionary; object fvSolution; }
solvers
{
    "alpha.water.*"
    {
        nAlphaCorr      1;
        nAlphaSubCycles 2;
        cAlpha          1;
        icAlpha         0;
        MULESCorr       yes;
        nLimiterIter    3;
        alphaApplyPrevCorr yes;
        solver          smoothSolver;
        smoother        symGaussSeidel;
        tolerance       1e-8;
        relTol          0;
    }
    "pcorr.*"
    {
        solver          GAMG;
        smoother        GaussSeidel;
        tolerance       1e-4;
        relTol          0.05;
        cacheAgglomeration false;
        nCellsInCoarsestLevel 100;
        agglomerator    faceAreaPair;
        mergeLevels     1;
    }
    p_rgh
    {
        solver          GAMG;
        smoother        GaussSeidel;
        nPreSweeps      0;
        nPostSweeps     2;
        tolerance       1e-6;
        relTol          0.02;
        cacheAgglomeration false;
        nCellsInCoarsestLevel 100;
        agglomerator    faceAreaPair;
        mergeLevels     1;
        maxIter         60;
    }
    p_rghFinal
    {
        $p_rgh;
        relTol          0;
    }
    "(U|k|omega)"
    {
        solver          smoothSolver;
        smoother        symGaussSeidel;
        tolerance       1e-6;
        relTol          0.1;
    }
    "(U|k|omega)Final" { $U; relTol 0; }
}
PIMPLE
{
    momentumPredictor   yes;
    nOuterCorrectors    1;
    nCorrectors         2;
    nNonOrthogonalCorrectors 1;
    correctPhi          no;
    moveMeshOuterCorrectors no;
}
relaxationFactors { equations { ".*" 1; } }
""")

    _wfile(os.path.join(case_dir, "system", "decomposeParDict"), f"""
FoamFile {{ version 2.0; format ascii; class dictionary; object decomposeParDict; }}
numberOfSubdomains {int(n_procs)};
method          scotch;
""")

    return {
        "case_dir": case_dir,
        "stl_info": stl_info,
        "reused_polymesh": reused,
        "omega": omega,
        "end_time_s": end_time_s,
    }


def parse_openfoam_forces(
    case_dir: str,
    speed_kmh: float,
    rpm_prop: float,
    diameter_m: float,
    yaw_deg: float = 0.0,
    waterline_y_m: float = 0.0,
    min_end_time_s: float | None = None,
) -> dict | None:
    """Parse OpenFOAM v2412 force.dat / moment.dat and integrate over stabilized last blade passage."""
    base_pp = os.path.join(case_dir, "postProcessing", "propellerForces")
    if not os.path.isdir(base_pp):
        return None
    # Collect across time folders if resumed from latestTime!
    t_dirs = []
    for d in os.listdir(base_pp):
        try:
            t_dirs.append((float(d), os.path.join(base_pp, d)))
        except ValueError:
            pass
    t_dirs.sort(key=lambda x: x[0])

    # Deduplicate overlapping timestamps deterministically (keeping latest resume write per timestamp)
    rows_f_by_t: dict[float, list[float]] = {}
    rows_m_by_t: dict[float, list[float]] = {}
    for _, td in t_dirs:
        fp = os.path.join(td, "force.dat")
        mp = os.path.join(td, "moment.dat")
        if os.path.exists(fp) and os.path.exists(mp):
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#"):
                        continue
                    parts = s.replace("(", " ").replace(")", " ").split()
                    if len(parts) >= 4:
                        try:
                            vals = [float(x) for x in parts[:4]]
                        except ValueError:
                            continue
                        if all(math.isfinite(v) for v in vals):
                            rows_f_by_t[vals[0]] = vals
            with open(mp, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#"):
                        continue
                    parts = s.replace("(", " ").replace(")", " ").split()
                    if len(parts) >= 4:
                        try:
                            vals = [float(x) for x in parts[:4]]
                        except ValueError:
                            continue
                        if all(math.isfinite(v) for v in vals):
                            rows_m_by_t[vals[0]] = vals

    common_t = sorted(set(rows_f_by_t.keys()) & set(rows_m_by_t.keys()))
    if len(common_t) < 3:
        return None

    fa = np.array([rows_f_by_t[tv] for tv in common_t], dtype=float)
    ma = np.array([rows_m_by_t[tv] for tv in common_t], dtype=float)
    t = fa[:, 0]
    fx, fy, fz, mz = fa[:, 1], fa[:, 2], fa[:, 3], ma[:, 3]

    if min_end_time_s is not None and float(t[-1]) < float(min_end_time_s):
        return None

    deg = t * (rpm_prop / 60.0) * 360.0
    deg_max = float(deg[-1])
    deg_start = max(deg_max - 120.0, deg_max * 0.50)
    mask = deg >= deg_start
    if mask.sum() < 5:
        mask = deg >= deg_max * 0.50

    t_w = t[mask]
    dt_w = np.gradient(t_w) if len(t_w) >= 2 else np.ones_like(t_w)
    w_sum = max(float(dt_w.sum()), 1e-12)

    def tavg(y):
        return float(np.sum(y[mask] * dt_w) / w_sum)

    Fx_m = tavg(fx)
    Fy_m = tavg(fy)
    Fz_m = tavg(fz)
    Q_m = abs(tavg(mz))
    Q_pp = float(np.max(np.abs(mz[mask])) - np.min(np.abs(mz[mask])))

    if not all(math.isfinite(v) for v in (Fx_m, Fy_m, Fz_m, Q_m, Q_pp)):
        return None

    v_ms = float(speed_kmh) / 3.6
    n_rps = float(rpm_prop) / 60.0
    omega = 2.0 * math.pi * n_rps
    P_w = Q_m * omega
    P_cv = P_w / 735.49875
    v_axial = v_ms * math.cos(math.radians(yaw_deg))
    eta = (Fz_m * v_axial / P_w) * 100.0 if P_w > 1.0 else 0.0
    J = v_axial / max(n_rps * diameter_m, 1e-6)
    q_dyn = RHO_WATER * (n_rps ** 2) * (diameter_m ** 4)

    return {
        "t_end_s": float(t[-1]),
        "deg_end": round(deg_max, 1),
        "v_kmh": round(float(speed_kmh), 2),
        "v_ms": round(v_ms, 4),
        "rpm_prop": round(float(rpm_prop), 1),
        "rpm_eng": round(float(rpm_prop) * (14000.0 / 9000.0), 1),
        "yaw_deg": float(yaw_deg),
        "waterline_y": round(float(waterline_y_m), 4),
        "d_ref_m": round(diameter_m, 5),
        "J": round(J, 4),
        "Fz_N": round(Fz_m, 2),
        "Fx_N": round(Fx_m, 2),
        "Fy_N": round(Fy_m, 2),
        "Q_Nm": round(Q_m, 3),
        "Q_pp_Nm": round(Q_pp, 2),
        "P_CV": round(P_cv, 2),
        "eta_pct": round(eta, 2),
        "KT": round(Fz_m / q_dyn, 5),
        "KQ": round((Q_m / diameter_m) / q_dyn, 5),
        "KFx": round(Fx_m / q_dyn, 5),
        "KFy": round(Fy_m / q_dyn, 5),
        "source": "cfd_real",
    }
