// A lookout above three ridgelines. Keep the skyline deterministic on re-render.
function random(i: number) {
  const n = Math.sin(i * 93.9898) * 43758.5453
  return n - Math.floor(n)
}

function trees(start: number, end: number, y: number, slope: number, size: number, count: number) {
  return Array.from({ length: count }, (_, i) => {
    const x = start + ((end - start) * (i + random(i))) / count
    return (
      <use
        key={i}
        href="#pine"
        transform={`translate(${x} ${y + slope * (x - start)}) scale(${size * (0.25 + random(i + 2))})`}
      />
    )
  })
}

export default function Dusk() {
  return (
    <svg aria-hidden="true" viewBox="0 0 1100 210" preserveAspectRatio="xMidYMid slice" className="dusk">
      <defs>
        <linearGradient id="sky" x2=".12" y2="1">
          <stop stopColor="#363062" />
          <stop offset=".48" stopColor="#7565bb" />
          <stop offset=".78" stopColor="#c68cbc" />
          <stop offset="1" stopColor="#ffbd99" />
        </linearGradient>
        <linearGradient id="shade">
          <stop stopColor="#242244" />
          <stop offset=".3" stopColor="#312a61" stopOpacity=".94" />
          <stop offset=".61" stopColor="#483780" stopOpacity=".12" />
          <stop offset=".91" stopColor="#59369e" stopOpacity="0" />
        </linearGradient>
        <radialGradient id="glow">
          <stop stopColor="#ffe8ad" stopOpacity=".9" />
          <stop offset="1" stopColor="#ffc582" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="beam">
          <stop stopColor="#fffcc5" stopOpacity="0" />
          <stop offset="1" stopColor="#fff6c0" stopOpacity=".56" />
        </linearGradient>
        <path
          id="pine"
          d="M0 1V-5L-8 -4L-4 -10L-7 -9L-3 -16L-6 -14L-2 -22L-4 -21L0 -34L4 -21L2 -22L6 -14L3 -16L7 -9L4 -10L8 -4L1 -5V1Z"
        />
        <path id="star" d="M0 -6Q.6 -.6 5 0Q.6 .6 0 6Q-.6 .6 -5 0Q-.6 -.6 0 -6" fill="#fff9de" />
      </defs>
      <path fill="url(#sky)" d="M0 0H1100V210H0z" />
      <ellipse cx="739" cy="180" rx="251" ry="86" fill="url(#glow)" opacity=".5" />
      {Array.from({ length: 112 }, (_, i) => (
        <circle
          key={i}
          cx={random(i + 23) * 1100}
          cy={random(i + 91) * 129}
          r={0.35 + random(i + 51) * 0.85}
          opacity={random(i + 17) * 0.7 + 0.22}
          fill="#fff4dd"
        />
      ))}
      <use href="#star" x="589" y="72" />
      <use href="#star" x="801" y="43" />
      <use href="#star" x="1010" y="67" />
      <use href="#star" x="470" y="38" />
      <g className="moon">
        <circle cx="716" cy="64" r="54" fill="url(#glow)" opacity=".24" />
        <path d="M722 42a22 22 0 1 0 15 32a21 21 0 0 1-15-32" fill="#fff3cf" />
      </g>
      <g fill="#fdd4cf" opacity=".4">
        <path d="M536 116l52-4 44 2 22 2zM652 128l64-4 48 3zM968 103l88-5 37 4z" />
        <path d="M588 101l19-2 24 2zM716 115l16-2 40 2z" />
      </g>
      <path
        fill="#8c6caa"
        d="M0 135L480 99l33 18 18-3 61 29 29-8 27-12 22 10 8-1 35 13 24-7 41-20 48 18 70-24 41 25 42-12 28 9 65-31 42 7v124H0z"
      />
      <path
        fill="#665799"
        d="M0 104l385 34 55-13 55 23 35-17 32-5 41 21 35-6 33 10 37 15 43-9 63-18 20 7 33-8 76 33 75-42 50-24 33 2v114H0Z"
      />
      <path
        fill="#493e80"
        d="M0 154l317-18 78-25 45 22 60 9 43 22 23-4 46 14 62-6 40 13 74-15 64-19 94 27 72-33 82-34v107H0Z"
      />
      <g fill="#352f65">
        {trees(355, 642, 145, 0.23, 0.95, 92)}
        {trees(994, 1100, 169, -0.38, 1, 54)}
        <path d="M0 141H365L661 205H0ZM976 170l124-50v90H947Z" />
      </g>
      <g fill="#242247">
        <path d="M0 150l397 9 112 22 63 7 43 14 89-5 91-22 65-12 27-13 35-5 57 11 22 16 51-4 48-29v71H0Z" />
        {trees(420, 575, 169, 0.19, 1.22, 46)}
        {trees(737, 887, 198, -0.29, 0.94, 64)}
        {trees(946, 1008, 152, 0.34, 1.3, 27)}
        {trees(1002, 1100, 183, -0.4, 2.45, 41)}
        <use href="#pine" transform="translate(1054 169) scale(2.7)" />
        <use href="#pine" transform="translate(811 178) scale(1.38)" />
      </g>
      <g transform="translate(916 87)">
        <path d="M-11 13l-7 51M11 13l7 51M-14 36h28M-15 57h30" stroke="#201e45" strokeWidth="4" />
        <path
          d="M-11 13l26 23-30 21M11 13l-26 23 30 21M-16 57l-23 12M-30 57h14M-28 56L10 38"
          fill="none"
          stroke="#201e45"
          strokeWidth="2.4"
        />
        <path fill="#211d42" d="M-16 -7h32v18h10v4h-52v-4h10zM-23 -7L0 -18 23 -7Z" />
        <path d="M0 -16v-13M-23 11V4h46v7M-19 4v7m38-7v7" fill="none" stroke="#221f44" strokeWidth="1.5" />
        <path d="M-13 -4h6v8h-6ZM-5 -4h7v8h-7ZM4 -4h5v8H4Z" fill="#ffe99e" />
        <path d="M-12 -4l-134-20v45L-12 4Z" fill="url(#beam)" />
        <circle r="25" cx="-10" fill="url(#glow)" opacity=".53" />
        <circle cx="0" cy="-29" r="1.7" fill="#ffc08d" />
      </g>
      <path fill="url(#shade)" d="M0 0h1100v210H0z" />
    </svg>
  )
}
