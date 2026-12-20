// Night sky for the lighting looks (built by the light-scene skill, see world/lighting/*.json).
// The same sky gradient as ProceduralSkyMaterial, plus a starfield, a Milky Way band and a moon
// drawn where the first directional light (the "sun" of the look) stands.
// Stars and band are only drawn on screen, not into the radiance cubemap, so they add nothing
// to the ambient light and reflections and cannot shimmer there.
shader_type sky;

// --- gradient: names match ProceduralSkyMaterial so a recipe sets either one -------------
uniform vec4 sky_top_color : source_color = vec4(0.023, 0.039, 0.11, 1.0);
uniform vec4 sky_horizon_color : source_color = vec4(0.11, 0.17, 0.32, 1.0);
uniform float sky_curve : hint_range(0.0, 1.0) = 0.15;
uniform float sky_energy_multiplier = 1.0;
uniform vec4 ground_bottom_color : source_color = vec4(0.035, 0.05, 0.1, 1.0);
uniform vec4 ground_horizon_color : source_color = vec4(0.11, 0.17, 0.32, 1.0);
uniform float ground_curve : hint_range(0.0, 1.0) = 0.02;
uniform float ground_energy_multiplier = 1.0;

// --- night ----------------------------------------------------------------------------
// 0 = none, 1 = a clear night far from any town. Up to about 2.
uniform float stars = 1.0;
uniform float milky_way = 1.0;
// Brightness of the moon disc; 0 hides it. moon_size_deg is its apparent diameter.
uniform float moon = 1.0;
uniform float moon_size_deg = 3.0;
// The band is the great circle perpendicular to this axis.
uniform vec3 milky_way_axis = vec3(0.3, 0.45, -0.85);
// Where along the band its bright core lies.
uniform vec3 milky_way_core = vec3(0.85, 0.2, 0.3);

const float PHI = 1.61803398875;

float hash11(float p) {
	p = fract(p * 0.1031);
	p *= p + 33.33;
	p *= p + p;
	return fract(p);
}

float hash13(vec3 p) {
	p = fract(p * 0.1031);
	p += dot(p, p.zyx + 31.32);
	return fract((p.x + p.y) * p.z);
}

float value_noise(vec3 p) {
	vec3 i = floor(p);
	vec3 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(
		mix(mix(hash13(i), hash13(i + vec3(1, 0, 0)), f.x),
			mix(hash13(i + vec3(0, 1, 0)), hash13(i + vec3(1, 1, 0)), f.x), f.y),
		mix(mix(hash13(i + vec3(0, 0, 1)), hash13(i + vec3(1, 0, 1)), f.x),
			mix(hash13(i + vec3(0, 1, 1)), hash13(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}

float fbm(vec3 p) {
	float sum = 0.0;
	float amp = 0.5;
	for (int i = 0; i < 5; i++) {
		sum += amp * value_noise(p);
		p = p * 2.03 + vec3(1.7, 9.2, 4.1);
		amp *= 0.5;
	}
	return sum;
}

float madfrac(float a, float b) {
	return a * b - floor(a * b);
}

// Nearest of n points spread evenly over the sphere (spherical Fibonacci, Keinert et al. 2015).
// Returns the point's index and its (chord) distance from p. Evenly spread, so no star is ever
// cut off at a cell edge, at any resolution.
vec2 nearest_fibonacci(vec3 p, float n) {
	float m = 1.0 - 1.0 / n;
	float phi = min(atan(p.y, p.x), PI);
	float cos_theta = p.z;
	float k = max(2.0, floor(log(n * PI * sqrt(5.0) * (1.0 - cos_theta * cos_theta)) / log(PHI * PHI)));
	float fk = pow(PHI, k) / sqrt(5.0);
	vec2 f = vec2(round(fk), round(fk * PHI));
	vec2 ka = 2.0 * f / n;
	vec2 kb = 2.0 * PI * (fract((f + 1.0) * PHI) - (PHI - 1.0));
	mat2 inv_b = mat2(vec2(ka.y, -ka.x), vec2(kb.y, -kb.x)) / (ka.y * kb.x - ka.x * kb.y);
	vec2 c = floor(inv_b * vec2(phi, cos_theta - m));
	float best = 8.0;
	float index = 0.0;
	for (int s = 0; s < 4; s++) {
		vec2 uv = vec2(float(s % 2), float(s / 2));
		float i = clamp(dot(f, uv + c), 0.0, n - 1.0);
		float phi2 = 2.0 * PI * madfrac(i, PHI - 1.0);
		float ct = m - 2.0 * i / n;
		float st = sqrt(max(0.0, 1.0 - ct * ct));
		vec3 q = vec3(cos(phi2) * st, sin(phi2) * st, ct);
		float d = dot(q - p, q - p);
		if (d < best) {
			best = d;
			index = i;
		}
	}
	return vec2(index, sqrt(best));
}

// One layer of stars. keep: share of points that are stars; boost: raises the share per pixel
// (used for the band). pixel: the angular size of one screen pixel.
vec3 star_layer(vec3 dir, float n, float keep, float seed, float pixel, float peak) {
	vec2 hit = nearest_fibonacci(dir, n);
	float h = hash11(hit.x * 1.37 + seed);
	if (h > keep) {
		return vec3(0.0);
	}
	float h2 = hash11(hit.x * 0.71 + seed * 3.1);
	float h3 = hash11(hit.x * 2.13 + seed * 7.7);
	// Most stars faint, a few bright: a steep power curve.
	float mag = pow(h2, 7.0);
	// Draw at least one pixel wide so no star flickers between pixels; bright ones a little wider.
	float radius = pixel * (0.65 + 0.9 * mag);
	float shape = exp(-pow(hit.y / radius, 2.0));
	vec3 tint = h3 < 0.5 ? mix(vec3(0.62, 0.74, 1.0), vec3(1.0), h3 * 2.0)
		: mix(vec3(1.0), vec3(1.0, 0.78, 0.55), (h3 - 0.5) * 2.0);
	return tint * shape * peak * (0.04 + mag);
}

void sky() {
	vec3 dir = EYEDIR;
	float v_angle = acos(clamp(dir.y, -1.0, 1.0));
	vec3 colour;
	if (dir.y >= 0.0) {
		float c = 1.0 - v_angle / (PI * 0.5);
		colour = mix(sky_horizon_color.rgb, sky_top_color.rgb,
			clamp(1.0 - pow(1.0 - c, 1.0 / sky_curve), 0.0, 1.0)) * sky_energy_multiplier;
	} else {
		float c = (v_angle - PI * 0.5) / (PI * 0.5);
		colour = mix(ground_horizon_color.rgb, ground_bottom_color.rgb,
			clamp(1.0 - pow(1.0 - c, 1.0 / ground_curve), 0.0, 1.0)) * ground_energy_multiplier;
	}

	// Thicker air near the horizon swallows the faint lights.
	float above = smoothstep(-0.02, 0.35, dir.y);

	// --- moon ---------------------------------------------------------------------------
	float moon_cover = 0.0;
	if (LIGHT0_ENABLED && moon > 0.0) {
		float ang = acos(clamp(dot(dir, LIGHT0_DIRECTION), -1.0, 1.0));
		float r = radians(moon_size_deg) * 0.5;
		moon_cover = 1.0 - smoothstep(r * 0.96, r, ang);
		vec3 tint = mix(vec3(1.0), LIGHT0_COLOR, 0.35);
		if (moon_cover > 0.0) {
			float maria = fbm(dir * 90.0 + 3.0);
			float surface = 0.72 + 0.5 * smoothstep(0.35, 0.65, maria);
			float limb = mix(0.75, 1.0, sqrt(max(0.0, 1.0 - pow(ang / r, 2.0))));
			colour = mix(colour, tint * 1.6 * moon * surface * limb, moon_cover);
		}
		float halo = exp(-ang / 0.05) * 0.12 + exp(-ang / 0.35) * 0.035;
		colour += tint * halo * moon * (1.0 - moon_cover);
	}

	if (!AT_CUBEMAP_PASS && dir.y > -0.05) {
		float pixel = max(length(fwidth(dir)), 0.0002);
		vec3 n_axis = normalize(milky_way_axis);
		float off_band = dot(dir, n_axis);
		float band = exp(-pow(off_band / 0.24, 2.0));
		float core = exp(-pow(off_band / 0.09, 2.0));
		float toward_core = 0.5 + 0.5 * dot(dir, normalize(milky_way_core));

		// --- Milky Way: soft glow, clumps and a dark dust lane -------------------------
		if (milky_way > 0.0) {
			float clumps = fbm(dir * 6.0);
			float fine = fbm(dir * 22.0 + 11.0);
			float glow = band * 0.35 + core * smoothstep(0.35, 0.75, clumps) * (0.7 + 0.6 * fine);
			glow *= 0.45 + 1.1 * toward_core * toward_core;
			float lane_centre = 0.025 * (fbm(dir * 3.0 + 5.0) - 0.5) * 4.0;
			float lane = exp(-pow((off_band - lane_centre) / 0.03, 2.0));
			glow *= 1.0 - 0.75 * lane * smoothstep(0.3, 0.6, fbm(dir * 9.0 + 2.0));
			vec3 tint = mix(vec3(0.55, 0.65, 1.0), vec3(1.0, 0.85, 0.7), core * toward_core);
			colour += tint * glow * 0.1 * milky_way * above * (1.0 - moon_cover);
		}

		// --- stars ---------------------------------------------------------------------
		if (stars > 0.0) {
			// A dust of faint stars, a few hundred bright ones, and a crowd of faint ones in the band.
			vec3 s = star_layer(dir, 30000.0, 0.5, 1.0, pixel, 0.3);
			s += star_layer(dir.zxy, 2500.0, 0.6, 7.0, pixel, 1.4);
			s += star_layer(dir.yzx, 60000.0, (band * 0.6 + core * 0.4) * milky_way, 13.0, pixel, 0.2);
			colour += s * stars * above * (1.0 - moon_cover);
		}
	}
	COLOR = colour;
}
