#include "option_parser.h"
#include "search_engine.h"

#include "utils/system.h"
#include "utils/timer.h"
#include "utils/logging.h"

#include "task_representation/fts_task.h"
#include "task_representation/labels.h"
#include "task_representation/sas_task.h"
#include "task_representation/transition_system.h"

#include "task_transformation/fts_factory.h"
#include "task_transformation/task_transformation.h"
#include "task_transformation/plan_reconstruction.h"

#include <fstream>
#include <iostream>

using namespace std;
using utils::ExitCode;

using namespace task_representation;
using namespace task_transformation;

int main(int argc, const char **argv) {
    utils::register_event_handlers();

    if (argc < 2) {
        cout << OptionParser::usage(argv[0]) << endl;
        utils::exit_with(ExitCode::INPUT_ERROR);
    }

    if (static_cast<string>(argv[1]) != "--help") {
        g_sas_task()->read_from_file(cin);
        if (g_sas_task()->get_num_axioms()) {
            cerr << "This configuration does not support axioms!"
                 << endl << "Terminating." << endl;
            utils::exit_with(ExitCode::UNSUPPORTED);
        }
        auto labels_and_transition_systems = create_labels_and_transition_systems(*g_sas_task());
        g_main_task = make_shared<FTSTask>(
            move(labels_and_transition_systems.second),
            move(labels_and_transition_systems.first));
        cout << "Main task constructed" << endl;
    }

    shared_ptr<TaskTransformation> transformer;

    // The command line is parsed twice: once in dry-run mode, to check for simple input
    // errors, and then in normal mode.
    bool is_unit_cost = g_sas_task()->is_unit_cost();
    try {
        // Must happen before the transformation: if the transformation solves
        // the task outright we save the plan below without ever parsing the
        // search options.
        OptionParser::parse_plan_filename(argc, argv);
        OptionParser::parse_cmd_line_transform(argc, argv, true, is_unit_cost);
        transformer = OptionParser::parse_cmd_line_transform(argc, argv, false, is_unit_cost);
    } catch (ArgError &error) {
        cerr << error << endl;
        OptionParser::usage(argv[0]);
        utils::exit_with(ExitCode::INPUT_ERROR);
    } catch (ParseError &error) {
        cerr << error << endl;
        utils::exit_with(ExitCode::INPUT_ERROR);
    }

    utils::Timer transform_timer;
    if (transformer) {
        cout << "Transform task... " << endl;
        auto transformation = transformer->transform_task(g_main_task);
        g_main_task = transformation.first;
        g_plan_reconstruction = transformation.second;
        //TODO is_unit_cost = g_main_task->is_unit_cost();
    } else {
        cout << "No further transformation of atomic FTS." << endl;
    }
    cout << "Transform time: " << transform_timer << endl;

    cout << "Main task: " << *g_main_task << endl;
    if (g_main_task->trivially_solved()) {
        cout << "Task solved without search" << endl;
        Plan plan (g_main_task.get());
        if (transformer) {
            utils::Timer reconstruct_timer;
            g_plan_reconstruction->reconstruct_plan(plan);
            cout << "Plan reconstruction time: " << reconstruct_timer << endl;
        }
        g_sas_task()->save_plan(plan.get_labels(),get_next_plan_name());
        cout << "Total time: " << utils::g_timer << endl;
        utils::exit_with(ExitCode::PLAN_FOUND);
    }

    shared_ptr<SearchEngine> engine;

    // The command line is parsed twice: once in dry-run mode, to
    // check for simple input errors, and then in normal mode.
    try {
        OptionParser::parse_cmd_line(argc, argv, true, is_unit_cost);
        engine = OptionParser::parse_cmd_line(argc, argv, false, is_unit_cost);
    } catch (ArgError &error) {
        cerr << error << endl;
        OptionParser::usage(argv[0]);
        utils::exit_with(ExitCode::INPUT_ERROR);
    } catch (ParseError &error) {
        cerr << error << endl;
        utils::exit_with(ExitCode::INPUT_ERROR);
    }

    utils::Timer search_timer;
    cout << "Start search." << endl;

    engine->search();
    search_timer.stop();

    engine->print_statistics();
    cout << "Search time: " << search_timer << endl;

    if (!engine->found_solution() && !g_fts_plan_filename.empty()) {
        Plan frontier(g_main_task.get());
        int h = -1, g = -1;
        if (engine->get_frontier_plan(frontier, h, g)) {
            string fn = g_fts_plan_filename + ".frontier";
            ofstream out(fn);
            out << "; frontier plan: " << frontier.get_labels().size() << " labels, h " << h
                << " g " << g << ", task has " << g_main_task->get_num_labels() << " labels" << endl;
            for (int label : frontier.get_labels())
                out << label << endl;
            cout << "FTS frontier plan (h=" << h << ", " << frontier.get_labels().size()
                 << " labels) written to " << fn << endl;
        }
        vector<Plan> plateau;
        int ph = engine->get_frontier_plateau(plateau);
        if (ph >= 0 && !plateau.empty()) {
            string fn = g_fts_plan_filename + ".plateau";
            ofstream out(fn);
            out << "; frontier plateau: " << plateau.size() << " paths, h " << ph << endl;
            for (const Plan &p : plateau) {
                out << "; path " << p.get_labels().size() << endl;
                for (int label : p.get_labels())
                    out << label << endl;
            }
            cout << "FTS frontier plateau (" << plateau.size() << " paths) written to " << fn << endl;
        }
    }
    if (engine->found_solution()) {
        Plan plan = engine->get_plan();

        plan.remove_redundant_actions();
        // cout << plan << endl;

        if (!g_fts_plan_filename.empty()) {
            // The plan in terms of the labels of the transformed task, which
            // is what a label order is over. The plan file written below is
            // in terms of the original operators and cannot be mapped back.
            ofstream fts_plan(g_fts_plan_filename);
            fts_plan << "; fts plan: " << plan.get_labels().size() << " labels, task has "
                     << g_main_task->get_num_labels() << " labels" << endl;
            for (int label : plan.get_labels())
                fts_plan << label << endl;
            cout << "FTS plan written to " << g_fts_plan_filename << endl;
        }

        if (transformer) {
            utils::Timer reconstruct_timer;
            cout << "Plan reconstruction " << *g_plan_reconstruction << endl;
            g_plan_reconstruction->reconstruct_plan(plan);

            cout << "Plan reconstruction time: " << reconstruct_timer << endl;
        }

        g_sas_task()->save_plan(plan.get_labels(),get_next_plan_name());
        cout << "Total time: " << utils::g_timer << endl;
        utils::exit_with(ExitCode::PLAN_FOUND);
    } else {
        cout << "Total time: " << utils::g_timer << endl;
        utils::exit_with(ExitCode::UNSOLVED_INCOMPLETE);
    }
}
