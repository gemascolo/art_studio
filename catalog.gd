extends SceneTree

func _initialize() -> void:
	var rows := []
	var cards := CardDatabase.new()
	cards.load_all_cards()
	for card in cards.all_cards():
		if card.card_type == "creature":
			rows.append(["Creatures", card.id, card.card_name, card.race, card.color])
	var heroes := HeroDatabase.new()
	heroes.load_all_heroes()
	for hero in heroes.all_heroes():
		rows.append(["Heroes", hero.id, hero.card_name, hero.race, hero.hero_class])
	for id in BuildingDatabase.ORDER:
		rows.append(["Buildings", id, BuildingDatabase.display_name(id), "", ""])
	var output := FileAccess.open(OS.get_cmdline_user_args()[0], FileAccess.WRITE)
	output.store_string(JSON.stringify(rows))
	output.close()
	quit()
