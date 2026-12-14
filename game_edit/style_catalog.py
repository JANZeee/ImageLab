"""Steam screenshots inspected by asset ID, never by the mutable display order.

Only a match in the current publisher listing is eligible on a cache miss.
These are style references, not evidence for game camera, UI or annotations.
"""

STEAM = {
    "fh5": (1551360, "Forza Horizon 5", (
        ("16be1ecc46e7c0a3aa68e646af904c66ea8e1c81", "sunset road"),
        ("4f2da231c28c5cb6a1ed4f62aaad6f51ca4a5c05", "snow mountain"),
        ("3654a5988db68f9b47740f9f6a9299682c365599", "night city"),
        ("af9712cbc5121307926cb3e7dfc7228d45940557", "desert truck"),
        ("3c16188972c826942f47991d91b0f6dc17e01fc9", "river truck"),
        ("733100a0e305025cfea4797c14cb55a9e2673521", "drift night"),
    )),
    "Cyberpunk 2077": (1091500, "Cyberpunk 2077", (
        ("872822c5e50dc71f345416098d29fc3ae5cd26c1", "city night neon"),
        ("b529b0abc43f55fc23fe8058eddb6e37c9629a6a", "night neon rain"),
        ("429db1d013a0366417d650d84f1eff02d1a18c2d", "sunset city"),
        ("f79fda81e6f3a37e0978054102102d71840f8b57", "road truck daylight"),
        ("e5a94665dbfa5a30931cff2f45cdc0ebea9fcebb", "road city daylight"),
    )),
    "stardew": (413150, "Stardew Valley", (
        ("b887651a93b0525739049eb4194f633de2df75be", "farm field daylight"),
        ("9ac899fe2cda15d48b0549bba77ef8c4a090a71c", "mine night"),
        ("4fa0866709ede3753fdf2745349b528d5e8c4054", "forest river"),
        ("d836f0a5b0447fb6a2bdb0a6ac5f954949d3c41e", "night farm"),
        ("6422d297347258086b389e3d5d9c0e0c698312e4", "interior"),
        ("a3ddf22cda3bd722df77dbdd58dbec393906b654", "field crops"),
    )),
    "subnautica": (264710, "Subnautica", (
        ("e182b6b20bb797500f9f63c561586d920d44e37c", "reef daylight"),
        ("970a13f246e33e0df26d93baf9f8e975732adb4b", "lava cave"),
        ("cebc378d2f7bc78978c21db4e3c5e12ccd067349", "base night"),
        ("623579a6693f6fc48033e619cacc4306f10eef15", "base daylight"),
        ("0ace7f8b4350b8fbdd16345a76bc30545256e918", "cave night"),
    )),
    "terraria": (105600, "Terraria", (
        ("8c03886f214d2108cafca13845533eaa3d87d83f", "house daylight"),
        ("ae168a00ab08104ba266dc30232654d4b3c919e5", "lava mine"),
        ("75ea9a7e39eb34b40efa1e6dfd2536098dc4734b", "sky daylight"),
        ("04dd9f0a5773b686a452ba480b951f83b3ed5061", "cave night"),
    )),
    "hades": (1145360, "Hades", (
        ("c0fed447426b69981cf1721756acf75369801b31", "dungeon"),
        ("bcb499a0dd001f4101823f99ec5094d2872ba6ee", "dungeon green"),
        ("217b70678a2eea71a974fba1a4cd8baa660581bb", "forest"),
        ("5e52844b891b54608eb51a850d6b53313eeed0f7", "lava"),
    )),
    "hollow-knight": (367520, "Hollow Knight", (
        ("d5b6edd94e77ba6db31c44d8a3c09d807ab27751", "cave"),
        ("a81e4231cc8d55f58b51a4a938898af46503cae5", "city red"),
        ("47f3523dbea462aff2ca4bc9f605faaf80a792b2", "house"),
        ("92c7e8f34c00bdb455070ecdd5b746f0d2f6d808", "night cave"),
    )),
    "ets2": (227300, "Euro Truck Simulator 2", (
        ("a944c7f801629bfa0cfb91fa7b23b4ff95e11753", "truck cockpit"),
        ("edbff61a062a49d1d97269e53b8afbffde05bb24", "truck mountain snow"),
        ("06aa11ece5d3303cfcfeafb3c81734258a7dd614", "truck city"),
        ("e76e3816ced57f87dd198b00caa55e7e8eab490e", "truck bridge"),
    )),
    "f1-25": (3059520, "F1® 25", (
        ("60d0c0201e2cf0a3e853b7a09769ec2dfef6d0ce", "grid"),
        ("b7ceebcf9cc08841bb01dc0c5a8c9a0a4654dbe6", "race corner"),
        ("8cea86bad59f4d20532ab124549d1afa27ffa18a", "race night"),
        ("cea541e72ef58d3a81ab872e6f9f743028ee5b55", "track"),
    )),
    "efootball": (1665460, "eFootball™", (
        ("49ce6b266cc60ed6d6c72a3284d7d58a5cb74364", "field match"),
        ("19198cc1acc851a60c4f29f5b906b1e1890eaa8a", "celebration"),
        ("9a83fe56604eea96110201d86d5c7495e1661d07", "celebration yellow"),
    )),
    "geometry-dash": (322170, "Geometry Dash", (
        ("05cb182b93131a5faf0516232a7ad27c83f2c0e8", "lava"),
        ("5aa7c52b6f29b138712c0e89c7f9f2791ec289a9", "green"),
        ("267a8eff67ed643e4f1d49054da5102a07b7ffae", "night"),
        ("0e841fa6622be28851d8aa9624bb0d727c533029", "purple"),
        ("d542f0b64117d289239b068582b7f94f2764063c", "dungeon"),
    )),
    "civ5": (8930, "Sid Meier's Civilization® V", (
        ("e6f9ef54f06ffebc9445d8b29d8d2054fa3185d4", "river forest"),
        ("aa383406a5f2979598b543d8f272d3ac145e357a", "coast"),
        ("84ee7ab3b0148a260359f8d5a78a2ab9033aa695", "hill"),
    )),
    "cities-skylines": (255710, "Cities: Skylines", (
        ("e0f842c9327df9defabf120b6c59e1ba42f54a75", "city daylight"),
        ("b5a4b72062b8c4ad677b242963e88c2e624cb1f9", "city night"),
        ("a4ebf2b3ad46e620d99fa471708d68b28ea4d7d1", "rail"),
        ("e90299bea1faee761c11c5242c4e6e89f3ef7fb9", "road daylight"),
    )),
    "aoe2de": (813780, "Age of Empires II: Definitive Edition", (
        ("83253675c7af3ad5f3f2c1dc2c43c667000e0c4a", "forest"),
        ("77792f8c4a7b375fc7c749b6336e61d61830920b", "city"),
        ("8f30a6ae45244f12ebdb48f99393aa9c93aaa398", "coast"),
    )),
}

ALIASES = {
    "stardew": ("stardew valley", "星露谷物语", "星露谷"),
    "subnautica": ("深海迷航",),
    "terraria": ("泰拉瑞亚",),
    "hades": ("哈迪斯", "黑帝斯"),
    "hollow-knight": ("hollow knight", "空洞骑士"),
    "ets2": ("euro truck simulator 2", "欧洲卡车模拟2", "欧卡2"),
    "f1-25": ("f1 25", "f1® 25", "f1 2025"),
    "efootball": ("实况足球",),
    "geometry-dash": ("geometry dash", "几何冲刺"),
    "civ5": ("civilization v", "civilization 5", "文明5", "文明 5"),
    "cities-skylines": ("cities: skylines", "cities skylines", "城市天际线", "城市：天际线"),
    "aoe2de": ("age of empires ii: definitive edition", "帝国时代2决定版"),
}
