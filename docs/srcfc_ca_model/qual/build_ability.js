// Builds the four 专业能力举证 decks. Usage: NODE_PATH=<dir with pptxgenjs> node build_ability.js [1 2 3 4]
const path = require("path");

const DECKS = {
  1: ["./deck1_requirements", "专业能力举证_1_需求分析和规划能力.pptx"],
  2: ["./deck2_design", "专业能力举证_2_算法方案设计能力.pptx"],
  3: ["./deck3_verification", "专业能力举证_3_算法验证能力.pptx"],
  4: ["./deck4_engineering", "专业能力举证_4_算法工程化能力.pptx"],
};

(async () => {
  const pick = process.argv.slice(2);
  for (const k of (pick.length ? pick : Object.keys(DECKS))) {
    const [mod, file] = DECKS[k];
    const out = await require(mod)(path.join(__dirname, file));
    console.log("wrote " + out);
  }
})();
