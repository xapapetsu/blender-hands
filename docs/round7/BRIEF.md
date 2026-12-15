1. Comprehensive independent research
Conduct an extensive multidisciplinary study of:
Professional fashion design and pattern drafting.
Industrial garment manufacturing.
Textile engineering and material science.
Professional digital garment creation.
Physically based cloth simulation.
Advanced garment sculpting.
Photorealistic textile shader development.
AAA video game clothing production.
Real-time garment deformation and optimization.
Investigate professional workflows associated with Marvelous Designer, CLO3D, Blender, ZBrush, Substance 3D Painter and Unreal Engine.
Study real-world garments, professional digital clothing assets and high-quality game characters. Examine how individual garments are constructed, how they deform and what makes them visually convincing.
Use reputable technical documentation, academic research, professional artist breakdowns, sewing resources and photographic references where available.
Translate your research into actionable, reusable Blender construction methods.
2. Conduct a forensic audit of the current implementation
Independently examine every existing garment and its generation code.
Investigate the following known deficiencies:
Inflated and angular shoulders.
Excessive sleeve cap accumulation.
Unnatural sleeve openings.
Potential fabric intersections and exposed interior surfaces.
Collars separating excessively from the neckline.
Inconsistent garment thickness.
Excessive or insufficient fabric compression.
Loss of intended garment silhouette during simulation.
Artificially smooth stretch garments.
Insufficient textile material differentiation.
Inconsistent seam and hem construction.
Footwear material and construction deficiencies.
Do not assume this list is exhaustive.
Identify additional deficiencies independently and rank them according to their impact on visual realism.
Distinguish confirmed root causes from hypotheses. Support conclusions with measurements, diagnostic renders and controlled experiments.
3. Completely master sleeve engineering
Sleeves are currently a recurring weakness across multiple garment categories. Make resolving this a primary research objective.
Conduct a comprehensive study of:
Sleeve cap geometry and height.
Armscye construction.
Sleeve cap ease.
Shoulder seam placement.
Sleeve pitch.
Underarm construction.
Pattern grain direction.
Dropped shoulders.
Set-in sleeves.
Raglan sleeves.
Oversized garment construction.
Short and long sleeve patterns.
Cuff construction.
Garment initialization and simulation poses.
Develop a controlled testing environment specifically for sleeves.
Generate multiple pattern variations while holding other variables constant. Compare their resulting silhouettes, compression, tension and collision behavior.
Investigate whether the current simulation pose, sewing constraints, pattern geometry, mesh resolution or physical parameters contribute to the recurring defects.
Develop a reusable sleeve-generation system capable of reliably producing different sleeve styles without unintended puffing, collapse, twisting or excessive compression.
Validate the solution across multiple garments before considering the issue resolved.
4. Develop a physically informed textile library
Build a reusable material and simulation library covering at minimum:
Lightweight cotton jersey.
Heavyweight cotton jersey.
French terry.
Brushed fleece.
Rigid denim.
Stretch denim.
Linen.
Polyester.
Nylon.
Elastane blends.
Athletic compression fabrics.
Swimwear fabric.
Wool.
Silk.
Satin weaves.
Leather.
Suede.
Knitted fabrics.
Rubber.
Footwear mesh.
Each material should include appropriate representations of:
Fabric mass.
Thickness.
Bending resistance.
Stretch resistance.
Shear resistance.
Friction.
Damping.
Compression behavior.
Directional elasticity.
Surface roughness.
Fiber sheen.
Weave structure.
Normal and displacement detail.
Light transmission where applicable.
Material-specific aging and wear.
Account for Blender's simulation limitations. Clearly document approximations and empirically calibrated settings.
Demonstrate that identical garment patterns constructed from different textiles produce recognizably different results.
A silk shirt, cotton shirt, denim shirt and leather shirt should remain distinguishable even in neutral clay renders through their physical behavior.
5. Master physically motivated wrinkle formation
Study and implement the relationships between fabric deformation and:
Gravity.
Tension.
Compression.
Friction.
Bending.
Twisting.
Contact.
Garment construction.
Material stiffness.
Excess fabric.
Movement.
Establish a hierarchy of fabric detail:
Primary folds defining silhouette.
Secondary folds supporting physical deformation.
Tertiary wrinkles providing localized realism.
Microscopic textile detail providing surface authenticity.
Avoid excessive wrinkle density, repeated patterns, arbitrary displacement and unnecessary geometric noise.
Understand where fabric should remain smooth. A convincing garment requires restraint as much as complexity.
6. Completely overhaul stretch garment generation
The athletic outfit and swimwear remain substantially behind the loose garments.
Conduct dedicated research into:
Negative ease.
Four-way stretch fabrics.
Compression garment construction.
Elastic recovery.
Reinforced waistbands.
Elastic binding.
Flatlock seams.
Lining construction.
Stretch-dependent surface appearance.
Panel-specific tension.
Athletic support structures.
Swimwear manufacturing.
Develop independent construction methods appropriate for fitted garments.
Eliminate the appearance of painted-on clothing and excessively glossy plastic materials.
Validate the results using leggings, sportswear, one-piece swimwear, a two-piece swimsuit and fitted athletic shirts.
7. Professional garment finishing
Research and implement garment-specific manufacturing details, including:
Folded hems.
Rolled hems.
Ribbed collars.
Overlock stitching.
Flatlock stitching.
Double-needle stitching.
Seam allowances.
Reinforced seams.
Seam puckering.
Bartacks.
Functional-looking pockets.
Belt loops.
Rivets.
Buttons and buttonholes.
Zippers.
Drawstrings.
Eyelets.
Elastic cuffs.
Interior lining.
Garment labels.
Maintain appropriate real-world scale.
Ensure these details conform to simulated garment surfaces and remain attached during deformation.
8. Develop AAA-quality textile shaders
Conduct a dedicated study of physically based textile rendering.
Develop materials that remain convincing at full-body, medium and extreme close-up distances.
Investigate:
Individual fiber response.
Woven and knitted structures.
Directional roughness.
Grazing-angle reflections.
Fabric fuzz.
Microfiber scattering.
Thread-level normal maps.
Seam-dependent material variation.
Stretch-dependent texture deformation.
Localized fading.
Abrasion.
Edge wear.
Subtle dye variation.
Appropriate subsurface and transmission behavior.
Eliminate repeating procedural noise, cloudy discoloration, artificial gloss and inconsistent texture scale.
Ensure materials remain convincing under multiple lighting conditions.
9. Preserve design intent
Every garment should begin with a defined design specification containing:
Garment type.
Intended fit.
Material.
Shoulder placement.
Sleeve length.
Garment length.
Circumference and ease.
Desired silhouette.
Construction style.
Intended fabric weight.
Measure the completed garment against its original specification.
A conventional T-shirt should not unintentionally become an oversized drop-shoulder shirt during simulation. Jeans should retain their specified cut. Sleeves and hems should terminate at their intended locations.
Correct the pattern or simulation when the completed garment deviates significantly from its specification.
10. Comprehensive validation and autonomous correction
For each garment, generate and inspect:
Front, rear and side renders.
Both three-quarter views.
Elevated and low-angle views.
Neutral clay renders.
Grazing-light renders.
Wireframe views.
Interior construction views.
Shoulder and sleeve close-ups.
Collar and neckline close-ups.
Seam and hem close-ups.
Fabric macro renders.
Contact and collision diagnostics.
Use numerical mesh inspection alongside visual evaluation.
Inspect for:
Self-intersections.
Body penetration.
Unintended openings.
Inverted normals.
Disconnected geometry.
Excessive stretching.
Excessive compression.
Incorrect seam correspondence.
Unstable simulation.
Unintended asymmetry.
Floating garment details.
Test garments during standing, walking, sitting, crouching, reaching and arm-raising poses.
Autonomously identify deficiencies, investigate their causes, implement corrections and rerender.
Preserve checkpoints. Compare every significant modification against its predecessor and revert regressions.
If repeated corrections fail, reconsider the underlying construction approach before continuing.
11. Persistent skill development
Convert successful discoveries into permanent, modular skill knowledge integrated with our existing MCP.
Maintain a structured record of:
Failure symptoms.
Root causes.
Conditions that reproduce failures.
Failed correction attempts.
Successful correction methods.
Prevention strategies.
Validation procedures.
Applicable garment categories.
Known limitations.
Confidence and verification status.
Separate experimental techniques from validated production techniques.
Develop automated regression tests for recurring problems.
The ultimate objective is for future character generations to benefit from this research immediately, without repeating the original investigation.
12. Benchmark and generalization testing
Recreate all six existing outfits:
Gray T-shirt and fitted jeans.
Green oversized T-shirt and denim shorts.
White sweatshirt and pink skirt.
Hoodie and sweatpants.
Athletic outfit.
Swimwear.
Preserve identical studio lighting, camera positions, character geometry and poses for direct comparisons.
Additionally, demonstrate generalization through three previously untested outfits:
A tailored button-up shirt with structured trousers.
A fitted leather jacket over a cotton shirt with straight-leg jeans.
A lightweight flowing summer dress.
Generate these from textual descriptions alone after completing the research and skill updates.
Record first-pass quality separately from refined quality.
13. Production readiness
Investigate how the resulting garments can be transferred into a professional real-time character pipeline.
Evaluate:
Retopology.
UV quality.
Texture baking.
Polygon budgets.
Level-of-detail generation.
Rigging compatibility.
Weight transfer.
Dynamic cloth regions.
Corrective deformation.
Material efficiency.
Export compatibility.
Maintain editable high-resolution source garments alongside optimized derivatives where practical.
14. Final deliverables
Provide:
Complete updated clothing skills.
Updated reusable Blender generation tools.
Textile simulation presets.
Textile shader library.
Pattern construction library.
Automated diagnostic tools.
Regression tests.
Editable Blender source files.
Before-and-after comparison sheets.
High-resolution garment close-ups.
Clay and textured comparisons.
A documented failure and resolution database.
An honest technical assessment of remaining limitations.
Generation time and iteration comparisons.
Operating instructions
Work autonomously and systematically. Use the available research, Blender and MCP capabilities extensively.
Prioritize solving fundamental construction problems before surface polishing.
Do not modify the character's anatomy, face, hair or unrelated systems.
Do not lower quality expectations because the assets are procedurally generated.
Do not declare a problem solved merely because a correction was attempted. Verify the result independently.
Maintain a persistent progress document so work can resume across context windows and sessions.
Checkpoint completed milestones and continue through the remaining authorized work.
The ultimate objective is to make an ordinary cotton T-shirt, denim jeans and sneakers convincing enough to withstand close visual inspection alongside contemporary AAA hero-character clothing, while retaining fully editable procedural construction and reliable reference-free generation.
How I'd manage this research
Given how much Claude has already accomplished, I'd allow this to span multiple sessions if necessary.
Phase
Research priority
Suggested effort
7A
Pattern drafting and sleeve engineering
25%
7B
Textile mechanics and simulation
20%
7C
Textile shaders and surface realism
20%
7D
Stretch garments
15%
7E
Manufacturing details
10%
7F
Validation and production readiness
10%
One additional instruction I'd emphasize given your specific project:
You are developing the clothing generation system itself. Every improvement should be evaluated according to whether it improves future garments generated in completely fresh sessions, including garments you have never previously constructed. A successful one-off render is insufficient evidence of a successful skill improvement.
That last instruction is particularly important. Your end product is the skill, and the renders are the evidence of its capabilities.