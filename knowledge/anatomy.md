# Head & neck anatomy for likeness modeling

A working study for building believable, specific human heads. It's organized by the decisions a modeler makes. Numbers are population norms, not ideals. A likeness must follow the **subject's** measurements (the reference wins), and the norms catch *implausible* results: fitting errors, base-mesh leftovers, stylization bleeding through. `likeness/anatomy.py` turns the numeric parts into an automatic check (`anatomy_check`).

---

## 1. How to use this

1. Measure the subject from the reference (landmarks, profile silhouette). This gives the targets.
2. After every fit, run `anatomy_check`. Values outside a norm's **plausible** range are either a real trait of the subject (confirm against the photo) or a modeling error (fix it).
3. Judge the *form* with the sections below: bony landmarks first, then soft tissue, then skin.
4. Silhouettes beat details. Check the profile and the ¾ outline before pores.

---

## 2. Landmark vocabulary (soft tissue)

| Name | Where | MediaPipe id |
|---|---|---|
| trichion (tr) | hairline at midline | ≈ 10 (upper forehead; hairline not detected) |
| glabella (g) | most prominent point between brows | 9 / 151 |
| nasion (n) | deepest point of the nasal root | 168 |
| pronasale (prn) | nose tip | 1 (4 is just above) |
| subnasale (sn) | columella meets upper lip | 2 / 94 |
| labrale superius (ls) | upper vermilion border, midline | 0 |
| stomion (sto) | lips meet | 13 (upper) / 14 (lower) |
| labrale inferius (li) | lower vermilion border | 17 |
| sublabiale (sl) | deepest point above chin | 18 / 200 |
| pogonion (pg) | most forward point of chin | 199 / 175 |
| menton / gnathion (me / gn) | lowest chin point | 152 |
| endocanthion (en) | inner eye corner | 133 (R), 362 (L) |
| exocanthion (ex) | outer eye corner | 33 (R), 263 (L) |
| pupil / iris centre | | 468 (R), 473 (L) |
| alare (al) | widest point of the nose wings | 129 / 358 (≈ 64 / 294) |
| cheilion (ch) | mouth corner | 61 (R), 291 (L) |
| zygion (zy) | widest point of the cheekbones | ≈ 234 / 454 |
| gonion (go) | jaw angle | ≈ 172 / 397 |

R and L are the **subject's** right and left. In a front image the subject's right is image-left; in Blender's front view it's −X.

---

## 3. The bony framework (why surfaces look the way they do)

Soft tissue mostly drapes bone, so get these planes right and the face reads as a skull.

- **Frontal bone:** the forehead curves back in two planes, front and sides, which turn at the *temporal ridges*. The brow ridge is stronger in men; in women the forehead is rounder and more vertical.
- **Orbits:** the sockets are larger than the eyes. The rim is highest at the upper outer quadrant, the bone is set back laterally, and the outer canthus sits about 15–20 mm behind the inner one. A flat-fronted face with eyes on one plane is the most common CG error.
- **Zygoma (cheekbone):** sets face width (zygion). The highlight runs up and back from below the outer canthus toward the ear.
- **Maxilla:** carries the nose base and the upper lip. The upper lip curves around the dental arch, because the teeth form a horseshoe. A flat mouth area means a missing dental arch.
- **Mandible:** the jaw angle (gonion) sits below and slightly in front of the earlobe. The jawline runs from gonion to chin, and the chin pad (mentalis) sits on the mental protuberance.
- **Mastoid and occiput:** the head extends well behind the ear. In profile the ear sits at roughly the middle of the skull's depth.
- **Cervical column:** the neck is not a vertical cylinder. It tilts forward about 15–20°, and the back of the neck starts higher than the front (nape at about mouth level, front at the chin–throat junction).

---

## 4. Proportions

### 4.1 Classical canons, and how often they're actually true

Artists use thirds and fifths, but measured populations deviate from them routinely. Treat the canons as starting guides, never as constraints.

- **Thirds** (trichion–nasion, nasion–subnasale, subnasale–menton): most real faces have unequal thirds. In a study of 1,050 young adults, the nose height usually did **not** equal the lower face height; about 81% of women had a shorter nose. 【PubMed 10096619】
- **Fifths:** the face is about five eye-widths across. In the same data, the orbital canon (intercanthal width = eye width) held for only about a third of people, and the nose was wider than the intercanthal distance in most. 【PubMed 10096619】
- **Mouth ≈ 1.5 × nose width:** true or exceeded for most people. 【PubMed 10096619】

### 4.2 Measured adult female norms (typical, mm)

These vary by population; check against the subject first.

| Measure | Typical | Plausible range | Source |
|---|---|---|---|
| Interpupillary distance | 62–64 | 56–70 | 【PMC3482776】【PMC8783922】 |
| Intercanthal width (en–en) | 31–35 | 27–39 | 【PMC3482776】【PMC8783922】 |
| Palpebral fissure width (ex–en) | 28–31 | 25–34 | 【PMC3482776】 |
| Palpebral fissure height | 9.5–11.5 | 8–13 | 【PMC3482776】 |
| Eye fissure inclination (ex above en) | +4° to +7° | −2° to +12° | 【PMC3482776】 |
| Outercanthal width (ex–ex) | 88–95 | 82–102 | 【PMC3482776】 |
| Nose width (al–al) | 31–36 | 27–42 | general anthropometry |
| Mouth width (ch–ch) | 46–52 | 40–58 | general anthropometry |
| Upper face width (zy–zy) | 125–140 | 115–150 | 【PMC8783922】 |
| Lower face width (go–go) | 95–125 | 90–135 | 【PMC8783922】 |
| Iris diameter (visible) | 11.5–12 | 10.5–13 | ocular anatomy |
| Eyeball diameter | about 24 | 22–25 | ocular anatomy |

The PMC8783922 widths are for a mixed-sex sample; female values sit at the lower end.

### 4.3 Profile angles

| Angle | Female typical | Notes | Source |
|---|---|---|---|
| Nasofrontal (g–n–prn) | about 133–140° measured; 115–135° quoted as ideal | measured norms run wider (more obtuse) than "ideal" tables | 【PMC9449246】【PMC6505355】 |
| Nasolabial (columella–sn–ls) | about 100–105° (ideal); about 104 ± 11° measured | more obtuse means an upturned tip | 【PMC6505355】【PMC9449246】 |
| Nasofacial | 30–40° | | 【PMC6505355】 |
| Nasomental | 120–132° | | 【PMC6505355】 |
| Tip projection (Goode) | about 0.55–0.62 of nasal length | | 【PMC6505355】【PMC9449246】 |
| Alar width / intercanthal | about 1.13 ± 0.11 | the alar base is slightly wider than the eye spacing | 【PMC9449246】 |

---

## 5. Region by region

### 5.1 Eyes and lids (where likeness lives or dies)

- **The eyeball is a sphere** of about 24 mm with a **corneal bulge**. The cornea has a smaller radius (about 7.8 mm) and magnifies the iris by about 10–15%. Without real corneal refraction, scale the iris up to compensate (the tool does ×1.13).
- **Lid coverage:** at rest the upper lid usually covers the top **1–2 mm of the iris**, and the lower lid sits at or just below the lower limbus. A fully exposed iris with sclera above it reads as surprise or fear. This is the classic "dead CG eye".
- **Fissure shape:** an almond, with the highest point of the upper lid **medial to the pupil centre** and the lowest point of the lower lid **lateral** to it. Females typically have a positive canthal tilt of about 4–7°.
- **Lid thickness:** the lid margins have real thickness (about 2 mm), with a **wet line** (waterline) and lashes growing from the front edge. Missing thickness makes eyes look painted on.
- **Medial canthus:** the pink **caruncle** and plica, a tear meniscus along the lower lid, and a soft shadow under the upper lid onto the sclera.
- **Sclera** is never white. It's warm off-white, picks up shadow from the lid and lashes, and gets redder toward the corners. Measured on this subject's photo it averaged about RGB 97/73/70 in the visible area.
- **Supratarsal crease:** height and visibility vary strongly by ethnicity (monolid to deep-set). Read it from the reference and never default it.
- **Brows** start above the inner canthus or alar line and peak above the outer limbus or lateral third. In women they sit at or above the orbital rim.
- **Lashes:** upper lashes are 8–12 mm, about 90–160 per lid, longest at the lateral third, and curl up. Lower lashes are 6–8 mm, sparse and short, and point down. Lashes clump: tips converge in groups of 3–5.

### 5.2 Nose

- Bony upper third (nasal bones), cartilaginous lower two thirds (upper and lower lateral cartilages). Light breaks across the dorsum at the **rhinion**.
- The tip has two **domes** (tip-defining points), which give two subtle highlights in many noses rather than one ball.
- **Columella show:** 2–4 mm in profile. The ala sits above the columella line.
- **Alar groove and nasolabial junction:** the ala attaches with a crease, not a smooth blend. Nostrils are tear-drop shaped and angle inward.

### 5.3 Mouth and lips

- The mouth wraps the **dental arch**: corners (cheilion) sit roughly below the medial iris limbus or pupil, and are set back about 1.5–2 cm from the lip front in profile.
- **Vermilion:** the upper lip is usually thinner than the lower (about 1 : 1.3–1.6). The **cupid's bow** and **philtral columns** run from the bow to the columella. The **tubercle** is the central bulge of the upper lip. There's a vermilion border (white roll) catching light.
- **Stomion:** at rest the lips meet, with a dark line and no gap. The commissure tucks in with the **modiolus** (muscle knot) just lateral to it.
- **Mentolabial sulcus:** the curve between the lower lip and chin. Its depth strongly shapes the profile.

### 5.4 Ear

- Length about **55–65 mm**. In a level head it spans roughly from **brow level to nose-base level**.
- The long axis tilts back about **15–20°**, roughly parallel to the nasal dorsum.
- Parts: helix, antihelix (Y-shaped crura), concha, tragus, antitragus, lobule. The concha is the deep bowl, and a convincing ear needs that depth (about 10–15 mm).
- The ear stands out from the skull at about **20–30°**. Seen from behind, the helix is visible.

### 5.5 Jaw, chin and neck

- The **jawline** is a ridge that light catches, with shadow under it: the submandibular plane runs back to the neck at roughly 100–120° to the neck front.
- In women the gonial angle is softer and the chin narrower and more rounded.
- **Neck:** the sternocleidomastoid runs from behind the ear to the sternum and clavicle. It's visible as a band when the head turns and forms the V at the jugular notch. The thyroid cartilage is subtle in women. Neck width is about the width of the jaw at the angles (minus soft tissue).
- **Nape:** the hairline usually sits at about the level of the earlobe to the mouth; the neck back is shorter than the front.

---

## 6. Soft tissue: muscles of expression and fat compartments

At neutral the muscles aren't contracting, but their bulk and attachments shape the surface.

| Muscle | Surface effect at rest / in motion |
|---|---|
| Orbicularis oculi | the round fullness around the eye. Its lower edge makes the lid–cheek junction and crow's feet |
| Frontalis | horizontal forehead lines; lifts the brows |
| Corrugator / procerus | vertical "11" lines and the horizontal nasal-root line |
| Levator labii superioris (+ alaeque nasi) | upper lip elevation; deepens the nasolabial fold |
| Zygomaticus major / minor | smile: pulls the corner up and back, bunches the cheek |
| Orbicularis oris | lip ring; the lips' fullness and the vertical lip lines |
| Risorius / buccinator | corner retraction; the cheek hollow |
| Depressor anguli oris | pulls the corners down (marionette line) |
| Mentalis | the chin pad; dimpling (peau d'orange) when tensed |
| Masseter | the jaw bulk in front of the ear; squares the lower face |
| Platysma | the thin neck sheet; neck bands with tension or age |

**Fat compartments** (superficial and deep) explain the curves of youth and age: the malar fat pad (apple of the cheek), nasolabial fat, jowl fat, buccal fat. In youth these are full and high. With age they deflate and descend, producing the tear trough, deeper nasolabial folds and jowls.

---

## 7. Variation: sex, age, ancestry, stylization

- **Sex (adult):** female faces tend toward a smaller brow ridge, more vertical forehead, higher and thinner brows, larger-looking eyes relative to the face, a smaller nose, fuller lips, a narrower chin and softer jaw angle, and less neck projection. Dimorphism appears mostly after puberty. 【Kesterke 2016, s13293-016-0076-8】
- **Age:** skin thins, the fat pads descend, the bone remodels (the orbits enlarge, the jaw recedes), the nose lengthens and the tip drops, and the lips thin and lengthen.
- **Ancestry:** variation in lid crease, nasal bridge height, alar width, lip fullness and facial flatness is large and continuous. Follow the reference; never use a stereotype preset.
- **Stylized references** (like AI-generated character sheets): eyes are often enlarged, skin too smooth, symmetry exaggerated, and views slightly inconsistent with each other. Decide explicitly whether to reproduce the stylization or "realize" it, and keep that decision consistent.

---

## 8. Skin as a material

- **Layers:** epidermis (about 0.1 mm; carries melanin), dermis (1–2 mm; blood gives red), subcutaneous fat. Light scatters deepest in red. Subsurface radii are roughly R : G : B = 1 : 0.4 : 0.2. At real scale the mean free path is a few millimetres for red. In Blender: Subsurface Scale ≈ 0.002–0.004 m, radius (1, 0.38, 0.22).
- **Specular:** skin IOR is about 1.4. Roughness varies: T-zone, nose and lips are shinier (about 0.3–0.4); cheeks are drier (about 0.45–0.55).
- **Micro-detail:** pores are about 0.05–0.25 mm, densest on the nose and cheeks; fine wrinkles follow tension lines. Use a normal or height detail in the 0.1–1 mm band. Without it, skin reads as plastic.
- **Color zones:** forehead yellowish, cheeks, nose and ears redder (blood), jaw bluish-grey (beard area, even in women slightly), lips red. Freckles and moles are flat pigment, not bumps.
- **Photo-projected texture contains lighting.** De-light it (the tool fits spherical-harmonic lighting) before using it as albedo, or the shading doubles up.

---

## 9. Topology for heads (when you rebuild or retopologize)

- Concentric **edge loops** around the eyes (orbicularis oculi) and mouth (orbicularis oris). A loop from the nose wing to the mouth corner along the nasolabial fold, and another down to the jaw for expression.
- Place **poles** (5- and 3-edge vertices) in flat, low-deformation areas: the temple, mid-cheek, under the jaw. Never put them on the lid margins or lip corners.
- Even quad density, with more around the eyes, lips, nose and ears.
- Keep the lid margins and lip borders as clean edge rings so creases and wet lines can be held.

---

## 10. Failure checklist: the "something is off" list

| Symptom | Usual cause | Check |
|---|---|---|
| Eyes look dead or staring | iris fully exposed, no lid coverage, no wet line, white sclera | lid-coverage check; sclera colour |
| Face looks flat or mask-like | eyes and cheeks on one plane, orbit depth missing | profile and ¾ silhouettes; outer canthus set-back |
| Mouth looks pasted on | no dental-arch curvature, corners not set back | top view; ¾ lip-corner depth |
| Uncanny symmetry | mirrored mesh *and* texture | asymmetry check; keep the subject's asymmetry |
| Plastic skin | uniform roughness, no pore detail, SSS too strong (waxy) | roughness map; micro-normal; SSS scale |
| Head looks small or big | cranium vs face ratio wrong; the hair adds volume | profile silhouette with hair; head length 17–20 cm |
| Neck wrong | vertical cylinder, nape too low, no SCM | profile neck angle |

---

## Sources

- Farkas-style 3D anthropometry by age group (PMC8531312); midface/IPD/face widths (PMC8783922); palpebral fissure and IPD by sex (PMC3482776); intercanthal-distance review (PMC9029890)
- Neoclassical canon frequencies in 1,050 young adults (PubMed 10096619)
- Ideal facial proportions table (PMC6505355); measured nasal angles by sex (PMC9449246); nasofrontal angle attractiveness (Naini et al., Kingston eprint 34062)
- Craniofacial sexual dimorphism, 3D Facial Norms (Kesterke et al. 2016, Biol Sex Differ 7:23)
