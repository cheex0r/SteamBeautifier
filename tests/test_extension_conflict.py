import unittest
import sys
import os

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

class TestSteamGridSyncConflict(unittest.TestCase):
    def test_source_has_threadpool_executor_with_max_workers(self):
        """Verify that the sync uses ThreadPoolExecutor with max_workers."""
        import re
        
        # Read the source file
        script_dir = os.path.dirname(os.path.abspath(__file__))
        sync_manager_path = os.path.join(script_dir, '..', 'src', 'cloud', 'steam_grid_sync_manager.py')
        
        with open(sync_manager_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        # Check for max_workers parameter
        has_max_workers = re.search(r'max_workers=\d+', content) is not None
        self.assertTrue(has_max_workers, "the sync should specify max_workers parameter")

if __name__ == '__main__':
    unittest.main()
